import {
  Body,
  Controller,
  HttpException,
  HttpStatus,
  Post,
  UseGuards,
} from '@nestjs/common';
import { RagService } from './rag.service';
import { JwtAuthGuard } from '../auth/guards/jwt-auth.guard';
import { RolesGuard } from '../auth/guards/roles.guard';
import { Roles } from '../auth/decorators/roles.decorator';
import { CurrentUser } from '../auth/decorators/current-user.decorator';
import type { AuthenticatedUser } from '../auth/types/authenticated-user.type';
import { IsString, MinLength, MaxLength, IsNotEmpty } from 'class-validator';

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

  constructor(private ragService: RagService) {}

  @Post('query')
  query(@CurrentUser() user: AuthenticatedUser, @Body() dto: RagQueryDto) {
    if (!this.limiter.allow(user.userId)) {
      throw new HttpException(TOO_MANY_QUESTIONS, HttpStatus.TOO_MANY_REQUESTS);
    }
    return this.ragService.query(user.organizationId, dto.question);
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
