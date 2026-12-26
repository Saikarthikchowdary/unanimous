import { z } from 'zod';
import { normaliseAddress } from '../../api/address';

/** The rules for the connect form, with a message that says exactly what is wrong. */
export const connectSchema = z.object({
  address: z.string().superRefine((value, ctx) => {
    const check = normaliseAddress(value);
    if (!check.ok) ctx.addIssue({ code: 'custom', message: check.problem });
  }),
  token: z.string().superRefine((value, ctx) => {
    if (!value) {
      ctx.addIssue({ code: 'custom', message: 'Paste the API token from your backend settings.' });
    } else if (/\s$/.test(value)) {
      ctx.addIssue({
        code: 'custom',
        message: 'The token ends with a space. Remove it: tokens never contain spaces.',
      });
    } else if (/^\s/.test(value)) {
      ctx.addIssue({
        code: 'custom',
        message: 'The token starts with a space. Remove it: tokens never contain spaces.',
      });
    } else if (/\s/.test(value)) {
      ctx.addIssue({ code: 'custom', message: 'The token has a space in it. Copy it again in one piece.' });
    } else if (value.length < 16) {
      ctx.addIssue({
        code: 'custom',
        message: 'That is too short to be a token (they are at least 16 characters).',
      });
    }
  }),
});

export type ConnectForm = z.infer<typeof connectSchema>;
