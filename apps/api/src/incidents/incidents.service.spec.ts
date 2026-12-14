import { NotFoundException } from '@nestjs/common';
import { IncidentsService } from './incidents.service';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import { RagService } from '../rag/rag.service';

// A status change re-indexes the incident for the assistant (its stored document shows the
// status) without making the request wait for the AI service.
describe('IncidentsService.updateIncidentStatus', () => {
  let db: {
    incident: { findFirst: jest.Mock; updateMany: jest.Mock };
    alert: { updateMany: jest.Mock };
  };
  let rag: { indexIncident: jest.Mock };
  let service: IncidentsService;

  beforeEach(() => {
    db = {
      incident: {
        findFirst: jest.fn().mockResolvedValue({ id: 'inc-1' }),
        updateMany: jest.fn().mockResolvedValue({ count: 1 }),
      },
      alert: { updateMany: jest.fn().mockResolvedValue({ count: 1 }) },
    };
    rag = { indexIncident: jest.fn().mockResolvedValue(undefined) };
    const tenantPrisma = { forOrg: jest.fn().mockReturnValue(db) };
    service = new IncidentsService(
      tenantPrisma as unknown as TenantPrismaService,
      rag as unknown as RagService,
    );
  });

  it.each(['OPEN', 'INVESTIGATING', 'RESOLVED'])(
    're-indexes the incident in its organization after a change to %s',
    async (status) => {
      await service.updateIncidentStatus('org-1', 'inc-1', status);
      expect(rag.indexIncident).toHaveBeenCalledWith('inc-1', 'org-1');
    },
  );

  it('answers without waiting for a hanging AI service', async () => {
    rag.indexIncident.mockImplementation(() => new Promise(() => undefined)); // never answers

    const outcome = await Promise.race([
      service
        .updateIncidentStatus('org-1', 'inc-1', 'RESOLVED')
        .then(() => 'answered'),
      new Promise((resolve) =>
        setTimeout(() => resolve('stalled'), 1000).unref(),
      ),
    ]);

    expect(outcome).toBe('answered');
  });

  it('does not re-index an incident that is not in the organization', async () => {
    db.incident.findFirst.mockResolvedValue(null);
    await expect(
      service.updateIncidentStatus('org-1', 'inc-other', 'RESOLVED'),
    ).rejects.toBeInstanceOf(NotFoundException);
    expect(rag.indexIncident).not.toHaveBeenCalled();
  });
});
