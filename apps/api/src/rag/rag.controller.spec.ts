import 'reflect-metadata';
import { HttpException, HttpStatus } from '@nestjs/common';
import { GUARDS_METADATA } from '@nestjs/common/constants';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { ROLES_KEY } from '../auth/decorators/roles.decorator';
import { RolesGuard } from '../auth/guards/roles.guard';
import type { AuthenticatedUser } from '../auth/types/authenticated-user.type';
import {
  MAX_QUESTION_LENGTH,
  QuestionRateLimiter,
  RagController,
  TOO_MANY_QUESTIONS,
} from './rag.controller';
import type { RagService } from './rag.service';

function user(userId: string): AuthenticatedUser {
  return {
    userId,
    email: 'x@example.com',
    role: 'VIEWER',
    organizationId: 'org-1',
  };
}

describe('RagController', () => {
  it('accepts a question of up to 500 characters and refuses a longer one', async () => {
    // The DTO class, as Nest's ValidationPipe sees it (the handler's second parameter type).
    const Dto = (
      Reflect.getMetadata(
        'design:paramtypes',
        RagController.prototype,
        'query',
      ) as (new () => object)[]
    )[1];
    const ok = plainToInstance(Dto, {
      question: 'x'.repeat(MAX_QUESTION_LENGTH),
    });
    const tooLong = plainToInstance(Dto, {
      question: 'x'.repeat(MAX_QUESTION_LENGTH + 1),
    });
    expect(await validate(ok)).toHaveLength(0);
    const errors = await validate(tooLong);
    expect(errors.map((e) => Object.keys(e.constraints ?? {}))).toEqual([
      ['maxLength'],
    ]);
  });

  it('answers 429 after 10 questions from one user within a minute', async () => {
    const service = {
      query: jest.fn().mockResolvedValue({ answer: 'a', sources: [] }),
    };
    const controller = new RagController(service as unknown as RagService);
    for (let i = 0; i < 10; i++) {
      await controller.query(user('u1'), { question: 'what happened?' });
    }
    let error: unknown;
    try {
      await controller.query(user('u1'), { question: 'what happened?' });
    } catch (err) {
      error = err;
    }
    expect(error).toBeInstanceOf(HttpException);
    expect((error as HttpException).getStatus()).toBe(
      HttpStatus.TOO_MANY_REQUESTS,
    );
    expect((error as HttpException).message).toBe(TOO_MANY_QUESTIONS);
    // another user is not affected
    await expect(
      controller.query(user('u2'), { question: 'what happened?' }),
    ).resolves.toBeDefined();
    expect(service.query).toHaveBeenCalledTimes(11);
  });

  it('the limit is a sliding window of one minute', () => {
    let now = 0;
    const limiter = new QuestionRateLimiter(2, 60_000, () => now);
    expect([
      limiter.allow('u'),
      limiter.allow('u'),
      limiter.allow('u'),
    ]).toEqual([true, true, false]);
    now = 59_999;
    expect(limiter.allow('u')).toBe(false);
    now = 60_000;
    expect(limiter.allow('u')).toBe(true);
  });

  it('reindex is for owners and admins only, enforced by RolesGuard', () => {
    const handler = Object.getOwnPropertyDescriptor(
      RagController.prototype,
      'reindex',
    )?.value as object;
    expect(Reflect.getMetadata(ROLES_KEY, handler)).toEqual(['OWNER', 'ADMIN']);
    expect(Reflect.getMetadata(GUARDS_METADATA, handler)).toContain(RolesGuard);
  });
});
