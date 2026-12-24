import { Injectable, NotFoundException } from '@nestjs/common';
import { Prisma } from '@prisma/client';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import type { RagQueryResponse } from './rag.service';

// Bounded history (docs/RAG_AUDIT_AND_DESIGN.md 5.10): the last 6 turns go to the AI service, each
// earlier answer cut to 500 characters. They are context only, never evidence: the assistant
// searches the database again on every question.
export const HISTORY_TURNS = 6;
export const HISTORY_ANSWER_CHARS = 500;
export const MAX_TURNS = 50; // per conversation
export const MAX_CONVERSATIONS = 100; // per user: the oldest are removed
export const TITLE_CHARS = 80;
export const CONVERSATION_NOT_FOUND = 'Conversation not found';
export const CONVERSATION_FULL =
  'This conversation has reached 50 questions. Please start a new conversation.';

export interface HistoryMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ConversationContext {
  history: HistoryMessage[];
  // What the previous answer searched (its servers, period and intents), for a follow-up question.
  previousScope: Record<string, unknown> | null;
  turns: number;
}

function cut(text: string, size: number): string {
  return text.length <= size ? text : `${text.slice(0, size - 1)}…`;
}

function json(value: unknown): Prisma.InputJsonValue | undefined {
  return value === undefined || value === null ? undefined : value;
}

/**
 * The assistant's conversations (R5, D39). Every query filters by the organization and by the
 * signed-in user: row-level security keeps other organizations out, and the user filter keeps
 * other users of the same organization out (they get 404, as if it did not exist). Both ids come
 * from the token, never from the request body.
 */
@Injectable()
export class ConversationsService {
  constructor(private readonly tenantPrisma: TenantPrismaService) {}

  list(organizationId: string, userId: string) {
    return this.tenantPrisma
      .forOrg(organizationId)
      .assistantConversation.findMany({
        where: { organizationId, userId },
        orderBy: { updatedAt: 'desc' },
        take: MAX_CONVERSATIONS,
        select: { id: true, title: true, createdAt: true, updatedAt: true },
      });
  }

  async get(organizationId: string, userId: string, id: string) {
    const conversation = await this.tenantPrisma
      .forOrg(organizationId)
      .assistantConversation.findFirst({
        where: { id, organizationId, userId },
        select: {
          id: true,
          title: true,
          createdAt: true,
          updatedAt: true,
          messages: {
            orderBy: { createdAt: 'asc' },
            select: {
              id: true,
              role: true,
              content: true,
              scope: true,
              citations: true,
              createdAt: true,
            },
          },
        },
      });
    if (!conversation) throw new NotFoundException(CONVERSATION_NOT_FOUND);
    return conversation;
  }

  async remove(organizationId: string, userId: string, id: string) {
    const { count } = await this.tenantPrisma
      .forOrg(organizationId)
      .assistantConversation.deleteMany({
        where: { id, organizationId, userId },
      });
    if (count === 0) throw new NotFoundException(CONVERSATION_NOT_FOUND);
  }

  /**
   * The user's own conversation as context for its next question; 404 for anyone else's.
   * Both reads run in one transaction (one organization setting, one BEGIN and COMMIT).
   */
  async context(
    organizationId: string,
    userId: string,
    id: string,
  ): Promise<ConversationContext> {
    const { conversation, recent } = await this.tenantPrisma.transactionForOrg(
      organizationId,
      async (db) => {
        const conversation = await db.assistantConversation.findFirst({
          where: { id, organizationId, userId },
          select: { _count: { select: { messages: true } } },
        });
        if (!conversation) throw new NotFoundException(CONVERSATION_NOT_FOUND);
        const recent = await db.assistantMessage.findMany({
          where: { conversationId: id, organizationId },
          orderBy: { createdAt: 'desc' },
          take: HISTORY_TURNS * 2,
          select: { role: true, content: true, scope: true },
        });
        return { conversation, recent };
      },
    );
    recent.reverse();
    const lastAnswer = [...recent]
      .reverse()
      .find((m) => m.role === 'assistant');
    const scope = lastAnswer?.scope;
    return {
      history: recent.map((m) => ({
        role: m.role === 'assistant' ? 'assistant' : 'user',
        content:
          m.role === 'assistant'
            ? cut(m.content, HISTORY_ANSWER_CHARS)
            : m.content,
      })),
      previousScope:
        scope && typeof scope === 'object' && !Array.isArray(scope)
          ? scope
          : null,
      turns: Math.floor(conversation._count.messages / 2),
    };
  }

  /**
   * Saves one question and its answer, in the given conversation (already checked to be the
   * user's own by context()) or in a new one titled by the question. Returns the conversation id.
   * The save and the clean-up of old conversations run in one transaction: they succeed or fail
   * together (the controller still returns the answer if they fail).
   */
  record(
    organizationId: string,
    userId: string,
    conversationId: string | undefined,
    question: string,
    reply: RagQueryResponse,
  ): Promise<string> {
    return this.tenantPrisma.transactionForOrg(organizationId, (db) =>
      this.save(db, organizationId, userId, conversationId, question, reply),
    );
  }

  private async save(
    db: Prisma.TransactionClient,
    organizationId: string,
    userId: string,
    conversationId: string | undefined,
    question: string,
    reply: RagQueryResponse,
  ): Promise<string> {
    // Both rows are written in one statement: without distinct times their order would be
    // undefined, and the conversation is read back in time order.
    const asked = new Date();
    const messages = {
      create: [
        { role: 'user', content: question, createdAt: asked },
        {
          role: 'assistant',
          createdAt: new Date(asked.getTime() + 1),
          content: reply.answer,
          scope: json(reply.scope),
          citations: json(reply.citations),
        },
      ],
    };
    if (conversationId) {
      await db.assistantConversation.update({
        where: { id_organizationId: { id: conversationId, organizationId } },
        data: { updatedAt: asked, messages },
      });
      return conversationId;
    }
    const created = await db.assistantConversation.create({
      data: {
        organizationId,
        userId,
        title: cut(question.trim().replace(/\s+/g, ' '), TITLE_CHARS),
        messages,
      },
      select: { id: true },
    });
    await this.prune(db, organizationId, userId);
    return created.id;
  }

  /** Keeps the user's newest MAX_CONVERSATIONS conversations. */
  private async prune(
    db: Prisma.TransactionClient,
    organizationId: string,
    userId: string,
  ) {
    const old = await db.assistantConversation.findMany({
      where: { organizationId, userId },
      orderBy: { updatedAt: 'desc' },
      skip: MAX_CONVERSATIONS,
      select: { id: true },
    });
    if (old.length === 0) return;
    await db.assistantConversation.deleteMany({
      where: { organizationId, userId, id: { in: old.map((c) => c.id) } },
    });
  }
}
