import {
  BadRequestException,
  Body,
  Controller,
  Delete,
  Get,
  HttpException,
  HttpStatus,
  Logger,
  Param,
  ParseUUIDPipe,
  Post,
  UseGuards,
} from '@nestjs/common';
import { RagService } from './rag.service';
import {
  CONVERSATION_FULL,
  ConversationsService,
  MAX_TURNS,
} from './conversations.service';
import { JwtAuthGuard } from '../auth/guards/jwt-auth.guard';
import { RolesGuard } from '../auth/guards/roles.guard';
import { Roles } from '../auth/decorators/roles.decorator';
import { CurrentUser } from '../auth/decorators/current-user.decorator';
import type { AuthenticatedUser } from '../auth/types/authenticated-user.type';
import {
  IsNotEmpty,
  IsOptional,
  IsString,
  IsTimeZone,
  IsUUID,
  MaxLength,
  MinLength,
} from 'class-validator';

export const MAX_QUESTION_LENGTH = 500;
export const QUESTIONS_PER_MINUTE = 10;
export const TOO_MANY_QUESTIONS =
  'Too many questions in a short time. Please wait a minute and try again.';

class RagQueryDto {
  @IsString()
  @MinLength(3)
  @MaxLength(MAX_QUESTION_LENGTH)
  @IsNotEmpty()
  question!: string;

  // A follow-up in one of the user's own conversations; without it a new conversation starts.
  @IsOptional()
  @IsUUID()
  conversationId?: string;

  // The browser's timezone (an IANA name such as Asia/Karachi), so "today" means the asker's day
  // (R6). Without it the AI service uses its own default.
  @IsOptional()
  @IsString()
  @MaxLength(64)
  @IsTimeZone()
  timezone?: string;
}

/**
 * At most `limit` questions per user in any 60-second window. Each question costs an LLM call,
 * so this protects the provider's rate limit and the organization's budget. Kept in memory: it
 * resets when the API restarts, which is acceptable for one API instance (documented, R1).
 */
export class QuestionRateLimiter {
  private readonly recent = new Map<string, number[]>();

  constructor(
    private readonly limit = QUESTIONS_PER_MINUTE,
    private readonly windowMs = 60_000,
    private readonly now: () => number = Date.now,
  ) {}

  allow(userId: string): boolean {
    const now = this.now();
    const times = (this.recent.get(userId) ?? []).filter(
      (t) => now - t < this.windowMs,
    );
    if (times.length >= this.limit) {
      this.recent.set(userId, times);
      return false;
    }
    times.push(now);
    this.recent.set(userId, times);
    return true;
  }
}

@Controller('rag')
@UseGuards(JwtAuthGuard)
export class RagController {
  private readonly limiter = new QuestionRateLimiter();
  private readonly logger = new Logger(RagController.name);

  constructor(
    private ragService: RagService,
    private conversations: ConversationsService,
  ) {}

  @Post('query')
  async query(
    @CurrentUser() user: AuthenticatedUser,
    @Body() dto: RagQueryDto,
  ) {
    if (!this.limiter.allow(user.userId)) {
      throw new HttpException(TOO_MANY_QUESTIONS, HttpStatus.TOO_MANY_REQUESTS);
    }
    const { organizationId, userId } = user;
    // 404 for a conversation that is not the user's own, before any model call.
    const context = dto.conversationId
      ? await this.conversations.context(
          organizationId,
          userId,
          dto.conversationId,
        )
      : undefined;
    if (context && context.turns >= MAX_TURNS) {
      throw new BadRequestException(CONVERSATION_FULL);
    }
    const reply = await this.ragService.query(
      organizationId,
      dto.question,
      context,
      dto.timezone,
    );
    // The answer matters more than its history: if saving fails, the user still gets it.
    const conversationId = await this.conversations
      .record(organizationId, userId, dto.conversationId, dto.question, reply)
      .catch((err: unknown) => {
        this.logger.error(
          `Could not save the assistant conversation: ${String(err)}`,
        );
        return undefined;
      });
    return { ...reply, conversationId };
  }

  // The signed-in user's own conversations, newest first.
  @Get('conversations')
  listConversations(@CurrentUser() user: AuthenticatedUser) {
    return this.conversations.list(user.organizationId, user.userId);
  }

  @Get('conversations/:id')
  getConversation(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.conversations.get(user.organizationId, user.userId, id);
  }

  // 200 with a body, as the web app's client expects JSON from every call.
  @Delete('conversations/:id')
  async deleteConversation(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    await this.conversations.remove(user.organizationId, user.userId, id);
    return { deleted: true };
  }

  // Re-embedding every incident of the organization is the most expensive assistant action:
  // owners and admins only (owner decision, R1).
  @Post('reindex')
  @UseGuards(RolesGuard)
  @Roles('OWNER', 'ADMIN')
  reindex(@CurrentUser() user: AuthenticatedUser) {
    return this.ragService.reindex(user.organizationId);
  }
}
