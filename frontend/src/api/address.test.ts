import { normaliseAddress } from './address';

describe('normaliseAddress', () => {
  it('accepts local addresses with a port, with or without http://', () => {
    expect(normaliseAddress('127.0.0.1:8765')).toEqual({ ok: true, origin: 'http://127.0.0.1:8765' });
    expect(normaliseAddress(' http://localhost:8000/ ')).toEqual({
      ok: true,
      origin: 'http://localhost:8000',
    });
  });
  it('explains what is wrong', () => {
    expect(normaliseAddress('127.0.0.1')).toMatchObject({
      ok: false,
      problem: expect.stringMatching(/port/),
    });
    expect(normaliseAddress('example.com:8765')).toMatchObject({
      ok: false,
      problem: expect.stringMatching(/this computer/),
    });
    expect(normaliseAddress('127.0.0.1:8765/api')).toMatchObject({
      ok: false,
      problem: expect.stringMatching(/without a path/),
    });
    expect(normaliseAddress('')).toMatchObject({ ok: false });
  });
});
