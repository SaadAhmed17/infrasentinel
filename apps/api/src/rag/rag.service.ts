import {
  Injectable,
  Logger,
  ServiceUnavailableException,
} from '@nestjs/common';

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
}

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
  ): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`${this.aiServiceUrl}${path}`, {
        method: 'POST',
        headers: this.headers(),
        body: JSON.stringify(body),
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

  query(organizationId: string, question: string): Promise<RagQueryResponse> {
    return this.callAiService<RagQueryResponse>(
      '/rag/query',
      { organizationId, question },
      ASSISTANT_UNAVAILABLE,
    );
  }

  reindex(organizationId: string): Promise<RagReindexResponse> {
    return this.callAiService<RagReindexResponse>(
      '/rag/reindex',
      { organizationId },
      REINDEX_UNAVAILABLE,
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
