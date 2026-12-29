import 'reflect-metadata';
import { BadRequestException, ValidationPipe } from '@nestjs/common';
import { CreateRuleDto } from './create-rule.dto';
import { UpdateRuleDto } from './update-rule.dto';
import { RulesController } from '../rules.controller';

// The same settings as the global pipe in main.ts.
const pipe = new ValidationPipe({ whitelist: true, transform: true });
const validate = (metatype: new () => object, body: unknown) =>
  pipe.transform(body, { type: 'body', metatype });

describe('rule request validation', () => {
  it('PATCH /rules/:id uses a real class, so the global ValidationPipe checks its body', () => {
    // `Partial<CreateRuleDto>` compiles to plain Object, which ValidationPipe skips entirely.
    const types = Reflect.getMetadata(
      'design:paramtypes',
      RulesController.prototype,
      'updateRule',
    ) as unknown[];
    expect(types[2]).toBe(UpdateRuleDto);
  });

  it('an update cannot move a rule to another organization or set its id', async () => {
    const result = (await validate(UpdateRuleDto, {
      name: 'CPU high',
      organizationId: 'org-b',
      id: 'other-id',
      isActive: false,
    })) as Record<string, unknown>;

    expect(result).toEqual({ name: 'CPU high' });
  });

  it('an update with an invalid value is rejected', async () => {
    await expect(
      validate(UpdateRuleDto, { severity: 'NOT_A_SEVERITY' }),
    ).rejects.toThrow(BadRequestException);
    await expect(
      validate(UpdateRuleDto, { businessHourStartUTC: 24 }),
    ).rejects.toThrow(BadRequestException);
  });

  it.each([
    ['update', UpdateRuleDto],
    ['create', CreateRuleDto],
  ])(
    'unusual-access fields are kept on %s (they were stripped before)',
    async (_name, metatype) => {
      const result = (await validate(metatype, {
        name: 'Off-hours sudo',
        ruleType: 'UNUSUAL_ACCESS',
        severity: 'HIGH',
        approvedUsernames: 'saad,hashim',
        businessHourStartUTC: 9,
        businessHourEndUTC: null,
      })) as Record<string, unknown>;

      expect(result.approvedUsernames).toBe('saad,hashim');
      expect(result.businessHourStartUTC).toBe(9);
      expect(result.businessHourEndUTC).toBeNull();
    },
  );
});
