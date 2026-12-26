import {
  Injectable,
  Logger,
  ServiceUnavailableException,
} from '@nestjs/common';
import type { ConversationContext } from './conversations.service';

export const ASSISTANT_UNAVAILABLE =
  'The AI assistant is unavailable right now. Please try again in a minute.';
export const REINDEX_UNAVAILABLE =
  'Reindexing is unavailable right now because the AI service cannot be reached. Please try again in a minute.';

export interface RagQueryResponse {
  answer: string;
  sources: {
    incidentId: string;
    title: string;
    severity: string;
    status: string;
    // null: included because it is recent or unresolved, not found by similarity
    relevance: number | null;
  }[];
  // Present only when the answer was written without the language model (it failed, timed
  // out or returned nothing): the incidents found are listed instead.
  notice?: string;
  // The fields below come only from the new pipeline (ASSISTANT_PIPELINE=v2 in the AI service).
  pipeline?: 'v2';
  // What was searched: the router's intents, period, timezone and servers.
  scope?: Record<string, unknown>;
  // The evidence items sent to the model, numbered E1, E2, ... in prompt order.
  evidence?: RagEvidence[];
  // The [E#] citations in the answer that point to evidence that was sent (invented ones are
  // removed by the AI service), each with the record behind it and a page link when one exists.
  citations?: RagCitation[];
  // "cited": every fact line cites evidence; null when no model wrote the answer.
  groundedness?: 'cited' | 'partly cited' | 'uncited' | null;
  // true: nothing matched, so the answer says so without calling the model.
  insufficientEvidence?: boolean;
  // The model that wrote the answer (absent when none did). Groq is the only model, so external
  // is true: the evidence was sent to Groq.
  model?: { provider: string; model: string | null; external: boolean };
  // Set when the answer is not from the evidence, so the page can show it in its own style (R6):
  // a refused change, something not recorded, a question about which server, data the assistant
  // can't see, or nothing found. Passed through unchanged.
  answerKind?:
    'declined' | 'not_recorded' | 'clarify' | 'not_visible' | 'insufficient';
}

export interface RagEvidence {
  id: string;
  type: string; // INCIDENT, EVENT, SERVER, RULE, RUNBOOK or CALCULATED
  sourceId: string | null;
  label: string;
  calculated: boolean;
}

export interface RagCitation {
  id: string;
  sourceType: string;
  sourceId: string | null;
  label: string;
  link: string | null;
}

// How long the API waits for the AI service. A question normally takes about 5 s; the
// service gives the language model 20 s before answering without it. Reindexing re-embeds
// every incident of the organization, so it gets longer.
export const QUERY_TIMEOUT_MS = 30_000;
export const REINDEX_TIMEOUT_MS = 5 * 60_000;
// Indexing one incident (when it is created, gets alerts or changes status) takes about a second.
// Callers never wait for it, and a short limit keeps a hanging AI service from piling up requests.
export const INDEX_TIMEOUT_MS = 10_000;

export interface RagReindexResponse {
  indexed: number;
}

@Injectable()
export class RagService {
  private readonly logger = new Logger(RagService.name);
  private readonly aiServiceUrl =
    process.env.AI_SERVICE_URL || 'http://localhost:8000';

  // Both headers are needed: without Content-Type, fetch sends the JSON body as
  // text/plain and FastAPI rejects it with 422.
  private headers(): Record<string, string> {
    return {
      'Content-Type': 'application/json',
      'x-internal-secret': process.env.AI_SERVICE_SHARED_SECRET ?? '',
    };
  }

  // Any failure (AI service down, LLM provider down, an error inside the service)
  // reaches the user as one clear 503 message; the details go to the log only.
  private async callAiService<T>(
    path: string,
    body: object,
    unavailableMessage: string,
    timeoutMs: number,
  ): Promise<T> {
    let response: Response;
    try {
      // Without a timeout a stuck AI service would hold the request open indefinitely.
      response = await fetch(`${this.aiServiceUrl}${path}`, {
        method: 'POST',
        headers: this.headers(),
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (err) {
      this.logger.error(`AI service ${path} unreachable: ${String(err)}`);
      throw new ServiceUnavailableException(unavailableMessage);
    }
    if (!response.ok) {
      this.logger.error(
        `AI service ${path} failed with status ${response.status}`,
      );
      throw new ServiceUnavailableException(unavailableMessage);
    }
    return response.json() as Promise<T>;
  }

  // context: for a follow-up question, the conversation's recent turns and the scope the previous
  // answer searched (ConversationsService.context). Never evidence: the AI service searches again.
  // timezone: the asker's browser timezone (R6), already checked by the controller's DTO.
  query(
    organizationId: string,
    question: string,
    context?: Pick<ConversationContext, 'history' | 'previousScope'>,
    timezone?: string,
  ): Promise<RagQueryResponse> {
    return this.callAiService<RagQueryResponse>(
      '/rag/query',
      {
        organizationId,
        question,
        ...(context && {
          history: context.history,
          previousScope: context.previousScope,
        }),
        ...(timezone && { timezone }),
      },
      ASSISTANT_UNAVAILABLE,
      QUERY_TIMEOUT_MS,
    );
  }

  reindex(organizationId: string): Promise<RagReindexResponse> {
    return this.callAiService<RagReindexResponse>(
      '/rag/reindex',
      { organizationId },
      REINDEX_UNAVAILABLE,
      REINDEX_TIMEOUT_MS,
    );
  }

  async indexIncident(
    incidentId: string,
    organizationId: string,
  ): Promise<void> {
    try {
      const response = await fetch(`${this.aiServiceUrl}/rag/index-incident`, {
        method: 'POST',
        headers: this.headers(),
        body: JSON.stringify({ incidentId, organizationId }),
        signal: AbortSignal.timeout(INDEX_TIMEOUT_MS),
      });
      if (!response.ok) {
        this.logger.error(
          `Failed to auto-index incident ${incidentId}: status ${response.status}`,
        );
      }
    } catch (err) {
      // Auto-indexing failure should never block incident creation itself —
      // worst case, the incident just isn't searchable until the next manual reindex.
      this.logger.error(`Failed to auto-index incident ${incidentId}: ${err}`);
    }
  }
}
