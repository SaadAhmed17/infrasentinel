import { Injectable, Logger } from '@nestjs/common';

export interface RagQueryResponse {
  answer: string;
  sources: {
    incidentId: string;
    title: string;
    severity: string;
    status: string;
    relevance: number;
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

  async query(
    organizationId: string,
    question: string,
  ): Promise<RagQueryResponse> {
    const response = await fetch(`${this.aiServiceUrl}/rag/query`, {
      method: 'POST',
      headers: this.headers(),
      body: JSON.stringify({ organizationId, question }),
    });

    if (!response.ok) {
      this.logger.error(`RAG query failed with status ${response.status}`);
      throw new Error('Failed to process query');
    }

    return response.json() as Promise<RagQueryResponse>;
  }

  async reindex(organizationId: string): Promise<RagReindexResponse> {
    const response = await fetch(`${this.aiServiceUrl}/rag/reindex`, {
      method: 'POST',
      headers: this.headers(),
      body: JSON.stringify({ organizationId }),
    });

    if (!response.ok) {
      this.logger.error(`RAG reindex failed with status ${response.status}`);
      throw new Error('Failed to reindex incidents');
    }

    return response.json() as Promise<RagReindexResponse>;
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
