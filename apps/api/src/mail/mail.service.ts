import { Injectable, Logger } from '@nestjs/common';
import * as nodemailer from 'nodemailer';
import type { Transporter } from 'nodemailer';

/** Base address of the web app, for links in emails (and invitation links). */
export function webUrl(): string {
  return (process.env.WEB_URL ?? 'http://localhost:3000').replace(/\/+$/, '');
}

export interface MailMessage {
  to: string;
  subject: string;
  /** Plain-text body (always sent, for mail clients without HTML). */
  text: string;
  /** Short intro line, button label and link, for the HTML version. */
  html?: { intro: string; buttonLabel: string; link: string; footer?: string };
}

/**
 * Sends email through SMTP (for example Gmail with an App Password). Settings come from the
 * API's .env: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS and MAIL_FROM.
 * If SMTP is not configured (tests, a fresh checkout), the email is written to the API log
 * instead of being sent, so the links can still be followed during development. In production
 * (NODE_ENV=production) only the subject is logged, as an error, never the links.
 */
@Injectable()
export class MailService {
  private readonly logger = new Logger(MailService.name);
  private readonly transporter?: Transporter;
  private readonly from?: string;

  constructor() {
    const { SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, MAIL_FROM } =
      process.env;
    if (SMTP_HOST && SMTP_USER && SMTP_PASS) {
      const port = Number(SMTP_PORT ?? 465);
      this.transporter = nodemailer.createTransport({
        host: SMTP_HOST,
        port,
        secure: port === 465, // 465 = TLS from the start; 587 upgrades with STARTTLS
        auth: { user: SMTP_USER, pass: SMTP_PASS },
      });
      this.from = MAIL_FROM || `InfraSentinel <${SMTP_USER}>`;
    }
  }

  get configured(): boolean {
    return this.transporter !== undefined;
  }

  async send(message: MailMessage): Promise<void> {
    if (!this.transporter) {
      // The body holds sign-in links (verification, password reset) that work for whoever
      // has them, so it only goes to the log outside production.
      if (process.env.NODE_ENV === 'production') {
        this.logger.error(
          `SMTP is not configured, so an email was not sent. Subject: ${message.subject}`,
        );
      } else {
        this.logger.warn(
          `SMTP is not configured, so this email was not sent.\nTo: ${message.to}\nSubject: ${message.subject}\n\n${message.text}`,
        );
      }
      return;
    }
    await this.transporter.sendMail({
      from: this.from,
      to: message.to,
      subject: message.subject,
      text: message.text,
      html: message.html
        ? renderHtml(message.subject, message.html)
        : undefined,
    });
  }
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** A small, inline-styled email (mail clients ignore stylesheets). */
function renderHtml(
  title: string,
  { intro, buttonLabel, link, footer }: NonNullable<MailMessage['html']>,
): string {
  const safeLink = escapeHtml(link);
  return `<!DOCTYPE html>
<html><body style="margin:0;background:#f1f5f9;font-family:Segoe UI,Arial,sans-serif;color:#0f172a">
  <div style="max-width:520px;margin:32px auto;background:#ffffff;border-radius:12px;padding:32px;border:1px solid #e2e8f0">
    <p style="margin:0 0 24px;font-size:18px;font-weight:600;color:#4f46e5">InfraSentinel</p>
    <h1 style="margin:0 0 12px;font-size:20px">${escapeHtml(title)}</h1>
    <p style="margin:0 0 24px;font-size:14px;line-height:1.6;color:#475569">${escapeHtml(intro)}</p>
    <a href="${safeLink}" style="display:inline-block;background:#4f46e5;color:#ffffff;text-decoration:none;padding:12px 20px;border-radius:8px;font-size:14px;font-weight:600">${escapeHtml(buttonLabel)}</a>
    <p style="margin:24px 0 0;font-size:12px;line-height:1.6;color:#64748b">If the button does not work, copy this link into your browser:<br><span style="word-break:break-all">${safeLink}</span></p>
    ${footer ? `<p style="margin:16px 0 0;font-size:12px;line-height:1.6;color:#64748b">${escapeHtml(footer)}</p>` : ''}
  </div>
</body></html>`;
}
