import { Test, TestingModule } from '@nestjs/testing';
import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  UnauthorizedException,
} from '@nestjs/common';
import { AuthService, UNVERIFIED_EMAIL_MESSAGE } from './auth.service';
import { PrismaService } from '../prisma/prisma.service';
import { JwtService } from '@nestjs/jwt';
import { EventsService } from '../events/events.service';
import { MailService } from '../mail/mail.service';
import * as bcrypt from 'bcrypt';
import * as crypto from 'crypto';

const sha256 = (s: string) =>
  crypto.createHash('sha256').update(s).digest('hex');

/** The first argument of the n-th call to a mock. */
const argOf = (m: jest.Mock, n: number): unknown =>
  (m.mock.calls as unknown[][])[n][0];

/** The token in the link of the n-th email sent (links end in ?token=<hex>). */
function tokenFromMail(send: jest.Mock, n = 0): string {
  const { text } = argOf(send, n) as { text: string };
  const match = /token=([0-9a-f]+)/.exec(text);
  if (!match) throw new Error('no link in email');
  return match[1];
}

describe('AuthService', () => {
  let service: AuthService;
  let prisma: {
    user: { findUnique: jest.Mock; update: jest.Mock; create: jest.Mock };
    organization: { create: jest.Mock };
    emailToken: {
      findFirst: jest.Mock;
      findUnique: jest.Mock;
      create: jest.Mock;
      deleteMany: jest.Mock;
      updateMany: jest.Mock;
    };
    $transaction: jest.Mock;
  };
  let jwt: { signAsync: jest.Mock; verifyAsync: jest.Mock };
  let mail: { send: jest.Mock };
  const originalSwitch = process.env.EMAIL_VERIFICATION_REQUIRED;

  const verifiedUser = async (password = 'correctpassword') => ({
    id: 'user-1',
    email: 'saad@test.com',
    passwordHash: await bcrypt.hash(password, 10),
    role: 'OWNER',
    organizationId: 'org-1',
    emailVerifiedAt: new Date('2026-01-01'),
    passwordChangedAt: null as Date | null,
  });

  beforeEach(async () => {
    prisma = {
      user: { findUnique: jest.fn(), update: jest.fn(), create: jest.fn() },
      organization: { create: jest.fn().mockResolvedValue({ id: 'org-1' }) },
      emailToken: {
        findFirst: jest.fn().mockResolvedValue(null),
        findUnique: jest.fn(),
        create: jest.fn(),
        deleteMany: jest.fn(),
        updateMany: jest.fn().mockResolvedValue({ count: 1 }),
      },
      $transaction: jest.fn(),
    };
    // The signup transaction runs against the same mock.
    prisma.$transaction.mockImplementation((fn: (tx: unknown) => unknown) =>
      fn(prisma),
    );
    jwt = {
      signAsync: jest.fn().mockResolvedValue('fake-token'),
      verifyAsync: jest.fn(),
    };
    mail = { send: jest.fn().mockResolvedValue(undefined) };

    const module: TestingModule = await Test.createTestingModule({
      providers: [
        AuthService,
        { provide: PrismaService, useValue: prisma },
        { provide: JwtService, useValue: jwt },
        { provide: EventsService, useValue: { record: jest.fn() } },
        { provide: MailService, useValue: mail },
      ],
    }).compile();

    service = module.get<AuthService>(AuthService);
  });

  afterEach(() => {
    if (originalSwitch === undefined)
      delete process.env.EMAIL_VERIFICATION_REQUIRED;
    else process.env.EMAIL_VERIFICATION_REQUIRED = originalSwitch;
  });

  it('rejects signup with an already-used email', async () => {
    prisma.user.findUnique.mockResolvedValue({ id: 'existing-user' });

    await expect(
      service.signup({
        email: 'taken@test.com',
        password: 'password123',
        organizationName: 'Test Org',
      }),
    ).rejects.toThrow(ConflictException);
  });

  it('rejects login with a non-existent email', async () => {
    prisma.user.findUnique.mockResolvedValue(null);

    await expect(
      service.login(
        { email: 'nobody@test.com', password: 'anything' },
        '127.0.0.1',
      ),
    ).rejects.toThrow(UnauthorizedException);
  });

  it('rejects login with a wrong password', async () => {
    prisma.user.findUnique.mockResolvedValue(await verifiedUser());

    await expect(
      service.login(
        { email: 'saad@test.com', password: 'wrongpassword' },
        '127.0.0.1',
      ),
    ).rejects.toThrow(UnauthorizedException);
  });

  it('accepts login with correct credentials and issues tokens', async () => {
    prisma.user.findUnique.mockResolvedValue(await verifiedUser());

    const result = await service.login(
      { email: 'saad@test.com', password: 'correctpassword' },
      '127.0.0.1',
    );

    expect(result).toHaveProperty('accessToken');
    expect(result).toHaveProperty('refreshToken');
  });

  describe('email verification', () => {
    const signupDto = {
      email: 'new@test.com',
      password: 'password123',
      organizationName: 'New Org',
    };

    beforeEach(() => {
      prisma.user.findUnique.mockResolvedValue(null);
      prisma.user.create.mockImplementation(
        ({ data }: { data: Record<string, unknown> }) => ({
          id: 'user-new',
          ...data,
        }),
      );
    });

    it('with the switch off, signup signs the user in and marks the email verified', async () => {
      delete process.env.EMAIL_VERIFICATION_REQUIRED;

      const result = await service.signup(signupDto);

      expect(result).toEqual({
        accessToken: 'fake-token',
        refreshToken: 'fake-token',
      });
      const { data } = argOf(prisma.user.create, 0) as {
        data: { emailVerifiedAt: Date | null };
      };
      expect(data.emailVerifiedAt).toBeInstanceOf(Date);
      expect(mail.send).not.toHaveBeenCalled();
    });

    it('with the switch on, signup sends a link instead of signing in and stores only its hash', async () => {
      process.env.EMAIL_VERIFICATION_REQUIRED = 'true';

      const result = await service.signup(signupDto);

      expect(result).toEqual({
        verificationRequired: true,
        email: 'new@test.com',
      });
      expect(jwt.signAsync).not.toHaveBeenCalled();
      const { data } = argOf(prisma.user.create, 0) as {
        data: { emailVerifiedAt: Date | null };
      };
      expect(data.emailVerifiedAt).toBeNull();

      const token = tokenFromMail(mail.send);
      expect(token).toHaveLength(64);
      const stored = argOf(prisma.emailToken.create, 0) as {
        data: { tokenHash: string; purpose: string };
      };
      expect(stored.data.purpose).toBe('VERIFY_EMAIL');
      expect(stored.data.tokenHash).toBe(sha256(token));
      expect(stored.data.tokenHash).not.toBe(token);
    });

    it('with the switch on, an unverified account with the right password is refused with a clear message', async () => {
      process.env.EMAIL_VERIFICATION_REQUIRED = 'true';
      prisma.user.findUnique.mockResolvedValue({
        ...(await verifiedUser()),
        emailVerifiedAt: null,
      });

      await expect(
        service.login(
          { email: 'saad@test.com', password: 'correctpassword' },
          '127.0.0.1',
        ),
      ).rejects.toThrow(new ForbiddenException(UNVERIFIED_EMAIL_MESSAGE));
    });

    it('with the switch on, an unverified account with a wrong password still gets the normal error', async () => {
      process.env.EMAIL_VERIFICATION_REQUIRED = 'true';
      prisma.user.findUnique.mockResolvedValue({
        ...(await verifiedUser()),
        emailVerifiedAt: null,
      });

      await expect(
        service.login(
          { email: 'saad@test.com', password: 'wrongpassword' },
          '127.0.0.1',
        ),
      ).rejects.toThrow(UnauthorizedException);
    });

    it('a valid verification link marks the email verified, is used up and signs the user in', async () => {
      prisma.emailToken.findUnique.mockResolvedValue({
        id: 'tok-1',
        userId: 'user-1',
        purpose: 'VERIFY_EMAIL',
        usedAt: null,
        expiresAt: new Date(Date.now() + 60_000),
      });
      prisma.user.update.mockResolvedValue(await verifiedUser());

      const result = await service.verifyEmail('abc123');

      expect(prisma.emailToken.findUnique).toHaveBeenCalledWith({
        where: { tokenHash: sha256('abc123') },
      });
      expect(prisma.emailToken.updateMany).toHaveBeenCalledWith(
        expect.objectContaining({ where: { id: 'tok-1', usedAt: null } }),
      );
      expect(result).toHaveProperty('accessToken');
    });

    it.each([
      ['unknown', null],
      [
        'expired',
        { purpose: 'VERIFY_EMAIL', usedAt: null, expiresAt: new Date(0) },
      ],
      [
        'already used',
        {
          purpose: 'VERIFY_EMAIL',
          usedAt: new Date(),
          expiresAt: new Date(Date.now() + 60_000),
        },
      ],
      [
        'for another purpose',
        {
          purpose: 'RESET_PASSWORD',
          usedAt: null,
          expiresAt: new Date(Date.now() + 60_000),
        },
      ],
    ])('rejects a %s verification link', async (_name, record) => {
      prisma.emailToken.findUnique.mockResolvedValue(
        record && { id: 'tok-1', userId: 'user-1', ...record },
      );

      await expect(service.verifyEmail('abc123')).rejects.toThrow(
        BadRequestException,
      );
      expect(prisma.user.update).not.toHaveBeenCalled();
    });

    it('rejects a link that another request used a moment earlier', async () => {
      prisma.emailToken.findUnique.mockResolvedValue({
        id: 'tok-1',
        userId: 'user-1',
        purpose: 'VERIFY_EMAIL',
        usedAt: null,
        expiresAt: new Date(Date.now() + 60_000),
      });
      prisma.emailToken.updateMany.mockResolvedValue({ count: 0 });

      await expect(service.verifyEmail('abc123')).rejects.toThrow(
        BadRequestException,
      );
    });

    it('does not resend a link to an account that is already verified', async () => {
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());

      const result = await service.resendVerification('saad@test.com');

      expect(result.message).toMatch(/If that account exists/);
      expect(mail.send).not.toHaveBeenCalled();
    });
  });

  describe('forgot password', () => {
    it('gives the same answer for an unknown email and sends nothing', async () => {
      prisma.user.findUnique.mockResolvedValue(null);

      const result = await service.forgotPassword(
        'nobody@test.com',
        '127.0.0.1',
      );

      expect(result.message).toMatch(/If an account exists/);
      expect(mail.send).not.toHaveBeenCalled();
      expect(prisma.emailToken.create).not.toHaveBeenCalled();
    });

    it('emails a reset link that expires in 30 minutes, even with verification switched off', async () => {
      delete process.env.EMAIL_VERIFICATION_REQUIRED;
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());

      const unknown = await service.forgotPassword(
        'saad@test.com',
        '127.0.0.1',
      );

      expect(unknown.message).toMatch(/If an account exists/);
      const sent = argOf(mail.send, 0) as { to: string; text: string };
      expect(sent.to).toBe('saad@test.com');
      expect(sent.text).toContain('/reset-password?token=');
      const stored = argOf(prisma.emailToken.create, 0) as {
        data: { purpose: string; tokenHash: string; expiresAt: Date };
      };
      expect(stored.data.purpose).toBe('RESET_PASSWORD');
      expect(stored.data.tokenHash).toBe(sha256(tokenFromMail(mail.send)));
      const minutes = (stored.data.expiresAt.getTime() - Date.now()) / 60_000;
      expect(minutes).toBeGreaterThan(29);
      expect(minutes).toBeLessThanOrEqual(30);
      // Older unused reset links stop working.
      expect(prisma.emailToken.deleteMany).toHaveBeenCalledWith({
        where: { userId: 'user-1', purpose: 'RESET_PASSWORD', usedAt: null },
      });
    });

    it('sends at most one reset link a minute per account', async () => {
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());
      prisma.emailToken.findFirst.mockResolvedValue({ id: 'recent' });

      await service.forgotPassword('saad@test.com', '127.0.0.1');

      expect(mail.send).not.toHaveBeenCalled();
      expect(prisma.emailToken.create).not.toHaveBeenCalled();
    });

    it('a valid reset link sets the new password, records when, and verifies the email', async () => {
      prisma.emailToken.findUnique.mockResolvedValue({
        id: 'tok-1',
        userId: 'user-1',
        purpose: 'RESET_PASSWORD',
        usedAt: null,
        expiresAt: new Date(Date.now() + 60_000),
      });
      prisma.user.findUnique.mockResolvedValue({
        ...(await verifiedUser()),
        emailVerifiedAt: null,
      });

      const result = await service.resetPassword(
        { token: 'abc123', newPassword: 'brand-new-password' },
        '127.0.0.1',
      );

      expect(result).toEqual({ success: true });
      const { data } = argOf(prisma.user.update, 0) as {
        data: {
          passwordHash: string;
          passwordChangedAt: Date;
          emailVerifiedAt: Date;
        };
      };
      expect(
        await bcrypt.compare('brand-new-password', data.passwordHash),
      ).toBe(true);
      expect(data.passwordChangedAt).toBeInstanceOf(Date);
      expect(data.emailVerifiedAt).toBeInstanceOf(Date);
      // A notice goes to the account's address.
      expect(mail.send).toHaveBeenCalledWith(
        expect.objectContaining({
          to: 'saad@test.com',
          subject: 'Your InfraSentinel password was changed',
        }),
      );
    });

    it('rejects an expired reset link without changing the password', async () => {
      prisma.emailToken.findUnique.mockResolvedValue({
        id: 'tok-1',
        userId: 'user-1',
        purpose: 'RESET_PASSWORD',
        usedAt: null,
        expiresAt: new Date(Date.now() - 1000),
      });

      await expect(
        service.resetPassword(
          { token: 'abc123', newPassword: 'brand-new-password' },
          '127.0.0.1',
        ),
      ).rejects.toThrow(BadRequestException);
      expect(prisma.user.update).not.toHaveBeenCalled();
    });

    it('signs out sessions that started before a password reset', async () => {
      const changedAt = new Date('2026-12-12T10:00:00Z');
      prisma.user.findUnique.mockResolvedValue({
        ...(await verifiedUser()),
        passwordChangedAt: changedAt,
      });

      jwt.verifyAsync.mockResolvedValue({
        sub: 'user-1',
        iat: changedAt.getTime() / 1000 - 60,
      });
      await expect(service.refreshTokens('old')).rejects.toThrow(
        UnauthorizedException,
      );

      jwt.verifyAsync.mockResolvedValue({
        sub: 'user-1',
        iat: changedAt.getTime() / 1000 + 60,
      });
      await expect(service.refreshTokens('new')).resolves.toHaveProperty(
        'accessToken',
      );
    });
  });

  describe('change password', () => {
    it('sets the new password, records when, and gives this session fresh tokens', async () => {
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());
      const before = Date.now();

      const result = await service.changePassword('user-1', {
        currentPassword: 'correctpassword',
        newPassword: 'brand-new-password',
      });

      const { data } = argOf(prisma.user.update, 0) as {
        data: { passwordHash: string; passwordChangedAt: Date };
      };
      expect(
        await bcrypt.compare('brand-new-password', data.passwordHash),
      ).toBe(true);
      // Dated at the start of the next whole second, after every token issued so far.
      const changedAt = data.passwordChangedAt.getTime();
      expect(changedAt % 1000).toBe(0);
      expect(changedAt).toBeGreaterThan(before);
      // Both fresh tokens carry exactly that second as their issue time.
      for (const [payload] of jwt.signAsync.mock.calls as [{ iat: number }][])
        expect(payload.iat).toBe(changedAt / 1000);
      expect(result).toEqual({
        success: true,
        accessToken: 'fake-token',
        refreshToken: 'fake-token',
      });
      // The tokens are issued after the change is saved.
      expect(prisma.user.update.mock.invocationCallOrder[0]).toBeLessThan(
        jwt.signAsync.mock.invocationCallOrder[0],
      );
    });

    it('signs out sessions from before the change, even from the same second, but keeps the new one', async () => {
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());
      await service.changePassword('user-1', {
        currentPassword: 'correctpassword',
        newPassword: 'brand-new-password',
      });
      const { data } = argOf(prisma.user.update, 0) as {
        data: { passwordChangedAt: Date };
      };
      const changedAtSeconds = data.passwordChangedAt.getTime() / 1000;
      prisma.user.findUnique.mockResolvedValue({
        ...(await verifiedUser()),
        passwordChangedAt: data.passwordChangedAt,
      });

      // A token issued in the same second as the change, just before it.
      jwt.verifyAsync.mockResolvedValue({
        sub: 'user-1',
        iat: changedAtSeconds - 1,
      });
      await expect(service.refreshTokens('old')).rejects.toThrow(
        UnauthorizedException,
      );

      // The tokens changePassword just issued.
      jwt.verifyAsync.mockResolvedValue({
        sub: 'user-1',
        iat: changedAtSeconds,
      });
      await expect(service.refreshTokens('new')).resolves.toHaveProperty(
        'accessToken',
      );
    });

    it('rejects a wrong current password without changing anything', async () => {
      prisma.user.findUnique.mockResolvedValue(await verifiedUser());

      await expect(
        service.changePassword('user-1', {
          currentPassword: 'wrongpassword',
          newPassword: 'brand-new-password',
        }),
      ).rejects.toThrow(UnauthorizedException);
      expect(prisma.user.update).not.toHaveBeenCalled();
      expect(jwt.signAsync).not.toHaveBeenCalled();
    });
  });
});
