import {
  Injectable,
  BadRequestException,
  ConflictException,
  ForbiddenException,
  Logger,
} from '@nestjs/common';
import { PrismaService } from '../prisma/prisma.service';
import { JwtService } from '@nestjs/jwt';
import * as bcrypt from 'bcrypt';
import * as crypto from 'crypto';
import { SignupDto } from './dto/signup.dto';
import { LoginDto } from './dto/login.dto';
import { UnauthorizedException } from '@nestjs/common';
import { EmailTokenPurpose, Prisma } from '@prisma/client';
import { EventsService } from '../events/events.service';
import { ChangePasswordDto } from './dto/change-password.dto';
import { ResetPasswordDto } from './dto/reset-password.dto';
import { MailMessage, MailService, webUrl } from '../mail/mail.service';

/** How long an email link stays valid. */
const VERIFY_EMAIL_TTL_MS = 24 * 60 * 60 * 1000; // 24 hours
const RESET_PASSWORD_TTL_MS = 30 * 60 * 1000; // 30 minutes
/** At most one new link per account and purpose in this window (stops email flooding). */
const EMAIL_LINK_COOLDOWN_MS = 60 * 1000;

const INVALID_LINK_MESSAGE =
  'This link is invalid or has expired. Please request a new one.';
export const UNVERIFIED_EMAIL_MESSAGE =
  'Please verify your email address before signing in.';
/** Same answer whether or not the account exists, so the endpoint can't be used to find accounts. */
const RESEND_VERIFICATION_RESPONSE = {
  message:
    'If that account exists and is not verified yet, a new verification link has been sent.',
};
const FORGOT_PASSWORD_RESPONSE = {
  message:
    'If an account exists for that email, a password reset link has been sent.',
};

/** Only the SHA-256 hash of an email link's token is stored, so a database leak can't be used to follow links. */
function hashToken(token: string): string {
  return crypto.createHash('sha256').update(token).digest('hex');
}

/** EMAIL_VERIFICATION_REQUIRED=true: new accounts must confirm their email before signing in. */
function emailVerificationRequired(): boolean {
  return process.env.EMAIL_VERIFICATION_REQUIRED === 'true';
}

@Injectable()
export class AuthService {
  private readonly logger = new Logger(AuthService.name);

  constructor(
    private prisma: PrismaService,
    private jwtService: JwtService,
    private eventsService: EventsService,
    private mailService: MailService,
  ) {}

  async signup(dto: SignupDto) {
    const existing = await this.prisma.user.findUnique({
      where: { email: dto.email },
    });
    if (existing) {
      throw new ConflictException('Email already in use');
    }

    const passwordHash = await bcrypt.hash(dto.password, 10);
    const verificationRequired = emailVerificationRequired();

    const result = await this.prisma.$transaction(
      async (tx: Prisma.TransactionClient) => {
        const org = await tx.organization.create({
          data: { name: dto.organizationName },
        });

        const user = await tx.user.create({
          data: {
            email: dto.email,
            passwordHash,
            organizationId: org.id,
            role: 'OWNER',
            // With verification switched off, new accounts count as verified straight away.
            emailVerifiedAt: verificationRequired ? null : new Date(),
          },
        });

        return { org, user };
      },
    );

    if (verificationRequired) {
      await this.sendVerificationEmail(result.user.id, result.user.email);
      return { verificationRequired: true, email: result.user.email };
    }

    return this.issueTokens(
      result.user.id,
      result.user.email,
      result.user.role,
      result.org.id,
    );
  }

  async login(dto: LoginDto, ipAddress: string) {
    const user = await this.prisma.user.findUnique({
      where: { email: dto.email },
    });

    if (!user) {
      await this.eventsService.record({
        eventType: 'AUTH_LOGIN_FAILURE',
        source: 'auth-service',
        severity: 'WARNING',
        message: `Failed login attempt for unknown email ${dto.email}`,
        metadata: { email: dto.email, ipAddress, reason: 'unknown_email' },
      });
      throw new UnauthorizedException('Invalid credentials');
    }

    const passwordValid = await bcrypt.compare(dto.password, user.passwordHash);
    if (!passwordValid) {
      await this.eventsService.record({
        eventType: 'AUTH_LOGIN_FAILURE',
        source: 'auth-service',
        severity: 'WARNING',
        message: `Failed login attempt for ${dto.email}`,
        metadata: { email: dto.email, ipAddress, reason: 'wrong_password' },
        organizationId: user.organizationId,
      });
      throw new UnauthorizedException('Invalid credentials');
    }

    // Checked only after the password, so this answer doesn't reveal anything to someone without it.
    if (emailVerificationRequired() && !user.emailVerifiedAt) {
      throw new ForbiddenException(UNVERIFIED_EMAIL_MESSAGE);
    }

    await this.eventsService.record({
      eventType: 'AUTH_LOGIN_SUCCESS',
      source: 'auth-service',
      severity: 'INFO',
      message: `Successful login for ${dto.email}`,
      metadata: { email: dto.email, ipAddress },
      organizationId: user.organizationId,
    });

    return this.issueTokens(
      user.id,
      user.email,
      user.role,
      user.organizationId,
    );
  }

  private async issueTokens(
    userId: string,
    email: string,
    role: string,
    organizationId: string,
    /** Issue time in seconds; defaults to now (see changePassword for why it is ever set). */
    issuedAt?: number,
  ) {
    const payload = {
      sub: userId,
      email,
      role,
      organizationId,
      ...(issuedAt !== undefined && { iat: issuedAt }),
    };

    const accessToken = await this.jwtService.signAsync(payload, {
      secret: process.env.JWT_ACCESS_SECRET,
      // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-explicit-any -- expiresIn requires a template-literal-typed string (e.g. "15m") that `process.env` values can't satisfy at compile time; runtime value is validated via .env.example.
      expiresIn: process.env.JWT_ACCESS_EXPIRY as any,
    });

    const refreshToken = await this.jwtService.signAsync(payload, {
      secret: process.env.JWT_REFRESH_SECRET,
      // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-explicit-any -- same as above, for the refresh token expiry.
      expiresIn: process.env.JWT_REFRESH_EXPIRY as any,
    });

    return { accessToken, refreshToken };
  }

  async refreshTokens(refreshToken: string) {
    let payload: {
      sub: string;
      email: string;
      role: string;
      organizationId: string;
      iat: number;
    };

    try {
      payload = await this.jwtService.verifyAsync(refreshToken, {
        secret: process.env.JWT_REFRESH_SECRET,
      });
    } catch {
      throw new UnauthorizedException('Invalid or expired refresh token');
    }

    // Confirm the user still exists and hasn't been deactivated/deleted since the token was issued
    const user = await this.prisma.user.findUnique({
      where: { id: payload.sub },
    });
    if (!user) {
      throw new UnauthorizedException('User no longer exists');
    }
    // A password reset signs out every session that started before it (iat is in seconds).
    if (
      user.passwordChangedAt &&
      payload.iat * 1000 < user.passwordChangedAt.getTime()
    ) {
      throw new UnauthorizedException(
        'Your password was changed. Please sign in again.',
      );
    }

    return this.issueTokens(
      user.id,
      user.email,
      user.role,
      user.organizationId,
    );
  }

  async acceptInvitation(dto: { token: string; password: string }) {
    const invitation = await this.prisma.invitation.findUnique({
      where: { token: dto.token },
    });

    if (!invitation || invitation.status !== 'PENDING') {
      throw new UnauthorizedException('Invalid or already-used invitation');
    }
    if (invitation.expiresAt < new Date()) {
      throw new UnauthorizedException('This invitation has expired');
    }

    const passwordHash = await bcrypt.hash(dto.password, 10);

    const result = await this.prisma.$transaction(
      async (tx: Prisma.TransactionClient) => {
        const user = await tx.user.create({
          data: {
            email: invitation.email,
            passwordHash,
            role: invitation.role,
            organizationId: invitation.organizationId,
            // The invitation link was emailed to this address, so opening it proves the address.
            emailVerifiedAt: new Date(),
          },
        });

        await tx.invitation.update({
          where: { id: invitation.id },
          data: { status: 'ACCEPTED' },
        });

        return user;
      },
    );

    return this.issueTokens(
      result.id,
      result.email,
      result.role,
      result.organizationId,
    );
  }
  async changePassword(userId: string, dto: ChangePasswordDto) {
    const user = await this.prisma.user.findUnique({ where: { id: userId } });
    if (!user) throw new UnauthorizedException('User not found');

    const isCurrentValid = await bcrypt.compare(
      dto.currentPassword,
      user.passwordHash,
    );
    if (!isCurrentValid) {
      throw new UnauthorizedException('Current password is incorrect');
    }

    const newHash = await bcrypt.hash(dto.newPassword, 10);
    // Signs out every other session. Token iat is in whole seconds, so the change is dated at
    // the start of the next second: every token issued until now, even earlier in this same
    // second, is older and refused. The fresh tokens below carry exactly that second as iat,
    // so this session alone stays signed in.
    const changedAtSeconds = Math.floor(Date.now() / 1000) + 1;
    await this.prisma.user.update({
      where: { id: userId },
      data: {
        passwordHash: newHash,
        passwordChangedAt: new Date(changedAtSeconds * 1000),
      },
    });

    const tokens = await this.issueTokens(
      user.id,
      user.email,
      user.role,
      user.organizationId,
      changedAtSeconds,
    );
    return { success: true, ...tokens };
  }

  /** Opens a verification link: marks the email as verified and signs the user in. */
  async verifyEmail(token: string) {
    const userId = await this.consumeEmailToken(token, 'VERIFY_EMAIL');
    const user = await this.prisma.user.update({
      where: { id: userId },
      data: { emailVerifiedAt: new Date() },
    });

    await this.eventsService.record({
      eventType: 'AUTH_EMAIL_VERIFIED',
      source: 'auth-service',
      severity: 'INFO',
      message: `Email address verified for ${user.email}`,
      metadata: { email: user.email },
      organizationId: user.organizationId,
    });

    return this.issueTokens(
      user.id,
      user.email,
      user.role,
      user.organizationId,
    );
  }

  async resendVerification(email: string) {
    const user = await this.prisma.user.findUnique({ where: { email } });
    if (user && !user.emailVerifiedAt) {
      await this.sendVerificationEmail(user.id, user.email);
    }
    return RESEND_VERIFICATION_RESPONSE;
  }

  /** Works whether or not email verification is switched on. */
  async forgotPassword(email: string, ipAddress: string) {
    const user = await this.prisma.user.findUnique({ where: { email } });
    if (!user) return FORGOT_PASSWORD_RESPONSE;

    const token = await this.createEmailToken(
      user.id,
      'RESET_PASSWORD',
      RESET_PASSWORD_TTL_MS,
    );
    if (!token) return FORGOT_PASSWORD_RESPONSE; // a link was sent less than a minute ago

    const link = `${webUrl()}/reset-password?token=${token}`;
    this.deliver({
      to: user.email,
      subject: 'Reset your InfraSentinel password',
      text: `Someone asked to reset the password for your InfraSentinel account.\n\nChoose a new password with this link (valid for 30 minutes, works once):\n${link}\n\nIf you did not ask for this, ignore this email: your password stays the same.`,
      html: {
        intro:
          'Someone asked to reset the password for your InfraSentinel account. The link is valid for 30 minutes and works once.',
        buttonLabel: 'Choose a new password',
        link,
        footer:
          'If you did not ask for this, ignore this email: your password stays the same.',
      },
    });

    await this.eventsService.record({
      eventType: 'PASSWORD_RESET_REQUESTED',
      source: 'auth-service',
      severity: 'INFO',
      message: `Password reset requested for ${user.email}`,
      metadata: { email: user.email, ipAddress },
      organizationId: user.organizationId,
    });

    return FORGOT_PASSWORD_RESPONSE;
  }

  /** Sets a new password from a reset link and signs out every existing session. */
  async resetPassword(dto: ResetPasswordDto, ipAddress: string) {
    const userId = await this.consumeEmailToken(dto.token, 'RESET_PASSWORD');
    const user = await this.prisma.user.findUnique({ where: { id: userId } });
    if (!user) throw new BadRequestException(INVALID_LINK_MESSAGE);

    const now = new Date();
    await this.prisma.user.update({
      where: { id: userId },
      data: {
        passwordHash: await bcrypt.hash(dto.newPassword, 10),
        passwordChangedAt: now,
        // The reset link was emailed to this address, so using it proves the address.
        emailVerifiedAt: user.emailVerifiedAt ?? now,
      },
    });
    await this.prisma.emailToken.deleteMany({
      where: { userId, purpose: 'RESET_PASSWORD', usedAt: null },
    });

    this.deliver({
      to: user.email,
      subject: 'Your InfraSentinel password was changed',
      text: `The password for your InfraSentinel account was just changed and every signed-in session was signed out.\n\nIf this was not you, reset your password again right away and tell your organization's owner.\n\nSign in: ${webUrl()}/login`,
      html: {
        intro:
          'The password for your InfraSentinel account was just changed and every signed-in session was signed out.',
        buttonLabel: 'Sign in',
        link: `${webUrl()}/login`,
        footer:
          "If this was not you, reset your password again right away and tell your organization's owner.",
      },
    });

    await this.eventsService.record({
      eventType: 'PASSWORD_RESET_COMPLETED',
      source: 'auth-service',
      severity: 'INFO',
      message: `Password reset completed for ${user.email}`,
      metadata: { email: user.email, ipAddress },
      organizationId: user.organizationId,
    });

    return { success: true };
  }

  private async sendVerificationEmail(userId: string, email: string) {
    const token = await this.createEmailToken(
      userId,
      'VERIFY_EMAIL',
      VERIFY_EMAIL_TTL_MS,
    );
    if (!token) return; // a link was sent less than a minute ago

    const link = `${webUrl()}/verify-email?token=${token}`;
    this.deliver({
      to: email,
      subject: 'Confirm your email address',
      text: `Welcome to InfraSentinel.\n\nConfirm your email address with this link (valid for 24 hours):\n${link}\n\nIf you did not create an account, you can ignore this email.`,
      html: {
        intro:
          'Welcome to InfraSentinel. Confirm your email address to finish setting up your account. The link is valid for 24 hours.',
        buttonLabel: 'Confirm email address',
        link,
        footer: 'If you did not create an account, you can ignore this email.',
      },
    });
  }

  /**
   * Creates a one-time link token and stores only its hash. Returns null (nothing created) if a
   * link of the same kind was created for this account in the last minute. Older unused links of
   * the same kind stop working, so only the newest link is valid.
   */
  private async createEmailToken(
    userId: string,
    purpose: EmailTokenPurpose,
    ttlMs: number,
  ): Promise<string | null> {
    const recent = await this.prisma.emailToken.findFirst({
      where: {
        userId,
        purpose,
        createdAt: { gt: new Date(Date.now() - EMAIL_LINK_COOLDOWN_MS) },
      },
    });
    if (recent) return null;

    await this.prisma.emailToken.deleteMany({
      where: { userId, purpose, usedAt: null },
    });
    const token = crypto.randomBytes(32).toString('hex');
    await this.prisma.emailToken.create({
      data: {
        userId,
        purpose,
        tokenHash: hashToken(token),
        expiresAt: new Date(Date.now() + ttlMs),
      },
    });
    return token;
  }

  /** Marks a link token as used and returns its user. Each link works once and only until it expires. */
  private async consumeEmailToken(
    token: string,
    purpose: EmailTokenPurpose,
  ): Promise<string> {
    const record = await this.prisma.emailToken.findUnique({
      where: { tokenHash: hashToken(token) },
    });
    if (
      !record ||
      record.purpose !== purpose ||
      record.usedAt ||
      record.expiresAt < new Date()
    ) {
      throw new BadRequestException(INVALID_LINK_MESSAGE);
    }
    // The usedAt: null condition makes the link single-use even if it is opened twice at once.
    const { count } = await this.prisma.emailToken.updateMany({
      where: { id: record.id, usedAt: null },
      data: { usedAt: new Date() },
    });
    if (count === 0) throw new BadRequestException(INVALID_LINK_MESSAGE);
    return record.userId;
  }

  /**
   * Sends an email without making the request wait for SMTP (failures are logged). This also keeps
   * "forgot password" from answering slower for accounts that exist.
   */
  private deliver(message: MailMessage) {
    this.mailService.send(message).catch((err: unknown) => {
      this.logger.error(
        `Could not send "${message.subject}" to ${message.to}: ${err instanceof Error ? err.message : String(err)}`,
      );
    });
  }
}
