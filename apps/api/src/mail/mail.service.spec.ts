import { Logger } from '@nestjs/common';
import { MailService, webUrl } from './mail.service';

describe('MailService', () => {
  const saved = { ...process.env };

  afterEach(() => {
    process.env = { ...saved };
    jest.restoreAllMocks();
  });

  it('writes the email to the log instead of sending it when SMTP is not configured', async () => {
    delete process.env.SMTP_HOST;
    const warn = jest
      .spyOn(Logger.prototype, 'warn')
      .mockImplementation(() => undefined);
    const mail = new MailService();

    expect(mail.configured).toBe(false);
    await mail.send({
      to: 'a@b.com',
      subject: 'Reset your password',
      text: 'Open http://x/reset?token=abc',
    });

    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0][0]).toContain('http://x/reset?token=abc');
  });

  it('in production logs only the subject, never the links, when SMTP is not configured', async () => {
    delete process.env.SMTP_HOST;
    process.env.NODE_ENV = 'production';
    const warn = jest
      .spyOn(Logger.prototype, 'warn')
      .mockImplementation(() => undefined);
    const error = jest
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);
    const mail = new MailService();

    await mail.send({
      to: 'a@b.com',
      subject: 'Reset your password',
      text: 'Open http://x/reset?token=abc',
    });

    expect(warn).not.toHaveBeenCalled();
    expect(error).toHaveBeenCalledTimes(1);
    const logged = String(error.mock.calls[0][0]);
    expect(logged).toContain('Reset your password');
    expect(logged).not.toContain('token=abc');
    expect(logged).not.toContain('a@b.com');
  });

  it('is configured when host, user and password are set', () => {
    process.env.SMTP_HOST = 'smtp.example.com';
    process.env.SMTP_USER = 'user@example.com';
    process.env.SMTP_PASS = 'secret';
    expect(new MailService().configured).toBe(true);
  });

  it('builds links from WEB_URL without a trailing slash', () => {
    process.env.WEB_URL = 'https://infrasentinel.example/';
    expect(webUrl()).toBe('https://infrasentinel.example');
    delete process.env.WEB_URL;
    expect(webUrl()).toBe('http://localhost:3000');
  });
});
