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
import {
  CONVERSATION_FULL,
  type ConversationsService,
} from './conversations.service';

// A conversation store that saves nothing (the tests below that need one pass their own).
function noConversations(over: Partial<Record<string, jest.Mock>> = {}) {
  return {
    context: jest.fn(),
    record: jest.fn().mockResolvedValue('conv-1'),
    ...over,
  } as unknown as ConversationsService;
}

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

  it('accepts an optional IANA timezone and refuses anything else', async () => {
    const Dto = (
      Reflect.getMetadata(
        'design:paramtypes',
        RagController.prototype,
        'query',
      ) as (new () => object)[]
    )[1];
    const errorsFor = async (timezone: unknown) =>
      (
        await validate(
          plainToInstance(Dto, { question: 'what happened?', timezone }),
        )
      ).map((e) => e.property);
    for (const zone of [undefined, 'Asia/Karachi', 'Europe/London', 'UTC']) {
      expect(await errorsFor(zone)).toEqual([]);
    }
    for (const bad of ['Mars/Olympus', '../../etc/passwd', 'x'.repeat(65), 5]) {
      expect(await errorsFor(bad)).toEqual(['timezone']);
    }
  });

  it("passes the asker's timezone to the assistant with the question", async () => {
    const service = {
      query: jest.fn().mockResolvedValue({ answer: 'a', sources: [] }),
    };
    const controller = new RagController(
      service as unknown as RagService,
      noConversations(),
    );
    await controller.query(user('u5'), {
      question: 'what happened today?',
      timezone: 'Europe/London',
    });
    await controller.query(user('u5'), { question: 'and now?' });
    expect(service.query).toHaveBeenNthCalledWith(
      1,
      'org-1',
      'what happened today?',
      undefined,
      'Europe/London',
    );
    expect(service.query).toHaveBeenNthCalledWith(
      2,
      'org-1',
      'and now?',
      undefined,
      undefined,
    );
  });

  it('answers 429 after 10 questions from one user within a minute', async () => {
    const service = {
      query: jest.fn().mockResolvedValue({ answer: 'a', sources: [] }),
    };
    const controller = new RagController(
      service as unknown as RagService,
      noConversations(),
    );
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

  it('a follow-up sends the conversation context and is saved in that conversation', async () => {
    const context = {
      history: [{ role: 'user', content: 'what happened on web-01?' }],
      previousScope: { serverIds: ['srv-1'] },
      turns: 1,
    };
    const contextOf = jest.fn().mockResolvedValue(context);
    const record = jest.fn().mockResolvedValue('conv-1');
    const conversations = noConversations({ context: contextOf, record });
    const service = {
      query: jest.fn().mockResolvedValue({ answer: 'a', sources: [] }),
    };
    const controller = new RagController(
      service as unknown as RagService,
      conversations,
    );
    const conversationId = '0b6f9a3e-6f5c-4f0e-9a51-6f0f4d8c2b11';
    const reply = await controller.query(user('u1'), {
      question: 'why?',
      conversationId,
    });
    expect(contextOf).toHaveBeenCalledWith('org-1', 'u1', conversationId);
    expect(service.query).toHaveBeenCalledWith(
      'org-1',
      'why?',
      context,
      undefined, // no timezone sent
    );
    expect(record).toHaveBeenCalledWith('org-1', 'u1', conversationId, 'why?', {
      answer: 'a',
      sources: [],
    });
    expect(reply).toEqual({
      answer: 'a',
      sources: [],
      conversationId: 'conv-1',
    });
  });

  it('a full conversation is refused before any model call', async () => {
    const service = { query: jest.fn() };
    const controller = new RagController(
      service as unknown as RagService,
      noConversations({
        context: jest
          .fn()
          .mockResolvedValue({ history: [], previousScope: null, turns: 50 }),
      }),
    );
    await expect(
      controller.query(user('u3'), {
        question: 'one more?',
        conversationId: '0b6f9a3e-6f5c-4f0e-9a51-6f0f4d8c2b11',
      }),
    ).rejects.toThrow(CONVERSATION_FULL);
    expect(service.query).not.toHaveBeenCalled();
  });

  it('the answer is still returned when saving it fails', async () => {
    const service = {
      query: jest.fn().mockResolvedValue({ answer: 'a', sources: [] }),
    };
    const controller = new RagController(
      service as unknown as RagService,
      noConversations({
        record: jest.fn().mockRejectedValue(new Error('db down')),
      }),
    );
    await expect(
      controller.query(user('u4'), { question: 'what happened?' }),
    ).resolves.toEqual({ answer: 'a', sources: [], conversationId: undefined });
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
