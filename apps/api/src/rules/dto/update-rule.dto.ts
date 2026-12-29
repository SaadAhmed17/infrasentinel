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

/**
 * Body of PATCH /rules/:id: the same fields as CreateRuleDto, all optional.
 * It must be a real class (not `Partial<CreateRuleDto>`, which compiles to plain Object and so
 * skips validation): the global ValidationPipe then removes every field not listed here, such as
 * organizationId, so a rule can't be moved to another organization.
 */
export class UpdateRuleDto {
  @IsOptional()
  @IsString()
  @IsNotEmpty()
  name?: string;

  @IsOptional()
  @IsEnum(RuleType)
  ruleType?: RuleType;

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

  // Unusual-access fields (only used when ruleType = UNUSUAL_ACCESS)
  @IsOptional()
  @IsString()
  @MaxLength(500)
  approvedUsernames?: string;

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

  @IsOptional()
  @IsEnum(Severity)
  severity?: Severity;
}
