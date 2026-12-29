import { Injectable, Logger } from '@nestjs/common';
import { aiServiceAuthHeaders } from '../common/ai-service-auth';

export interface AnomalyScoreResponse {
  serverId: string;
  reconstructionError: number;
  threshold: number;
  isAnomaly: boolean;
  windowSize: number;
  error?: string;
}

// The rule engine waits for each score in its tick, so a hanging AI service must not hold it
// (DEF-26). Scoring reads at most 200 readings and normally answers well within this.
export const ANOMALY_SCORE_TIMEOUT_MS = 5_000;

@Injectable()
export class AnomalyService {
  private readonly logger = new Logger(AnomalyService.name);
  private readonly aiServiceUrl =
    process.env.AI_SERVICE_URL || 'http://localhost:8000';

  /**
   * The LSTM score of one server. `organizationId` must come from the server record the caller
   * loaded, never from a request: the AI service reads that organization's metrics only (D33).
   */
  async getAnomalyScore(
    serverId: string,
    organizationId: string,
  ): Promise<AnomalyScoreResponse | null> {
    try {
      const query = new URLSearchParams({ organizationId });
      const response = await fetch(
        `${this.aiServiceUrl}/anomaly-score/${encodeURIComponent(serverId)}?${query}`,
        {
          headers: aiServiceAuthHeaders(),
          signal: AbortSignal.timeout(ANOMALY_SCORE_TIMEOUT_MS),
        },
      );
      if (!response.ok) {
        this.logger.warn(
          `AI service returned ${response.status} for server ${serverId}`,
        );
        return null;
      }
      const data = (await response.json()) as AnomalyScoreResponse;
      if (data.error) {
        this.logger.debug(
          `No anomaly score available for ${serverId}: ${data.error}`,
        );
        return null;
      }
      return data;
    } catch (err) {
      this.logger.error(
        `Failed to reach AI service for server ${serverId}: ${err}`,
      );
      return null;
    }
  }
}
