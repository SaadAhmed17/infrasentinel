import {
  IsEnum,
  IsIn,
  IsInt,
  IsNotEmpty,
  IsNumber,
  IsString,
  IsOptional,
  Max,
  MaxLength,
  Min,
} from 'class-validator';
import {
  RuleType,
  MetricField,
  ComparisonOperator,
  Severity,
} from '@prisma/client';
import { GROUPABLE_EVENT_FIELDS, KNOWN_EVENT_TYPES } from '../rule-config';

export class CreateRuleDto {
  @IsString()
  @IsNotEmpty()
  name: string;

  @IsEnum(RuleType)
  ruleType: RuleType;

  // Metric-threshold fields (optional — only used when ruleType = METRIC_THRESHOLD)
  @IsOptional()
  @IsEnum(MetricField)
  metricField?: MetricField;

  @IsOptional()
  @IsEnum(ComparisonOperator)
  operator?: ComparisonOperator;

  @IsOptional()
  @IsNumber()
  threshold?: number;

  @IsOptional()
  @IsNumber()
  @Min(1)
  durationSeconds?: number;

  // Event-frequency fields (optional — only used when ruleType = EVENT_FREQUENCY)
  @IsOptional()
  @IsIn(KNOWN_EVENT_TYPES)
  eventType?: string;

  @IsOptional()
  @IsIn(GROUPABLE_EVENT_FIELDS)
  groupByField?: string;

  @IsOptional()
  @IsNumber()
  @Min(1)
  maxCount?: number;

  @IsOptional()
  @IsNumber()
  @Min(1)
  windowSeconds?: number;

  // Unusual-access fields (optional — only used when ruleType = UNUSUAL_ACCESS)
  @IsOptional()
  @IsString()
  @MaxLength(500)
  approvedUsernames?: string; // comma-separated, e.g. "saad,hashim"

  @IsOptional()
  @IsInt()
  @Min(0)
  @Max(23)
  businessHourStartUTC?: number | null;

  @IsOptional()
  @IsInt()
  @Min(0)
  @Max(23)
  businessHourEndUTC?: number | null;

  @IsEnum(Severity)
  severity: Severity;
}
