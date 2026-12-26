import type { BackendStatus, SettingItem, SettingsView } from '../api/types';

export const BACKEND = 'http://127.0.0.1:8765';
export const TOKEN = 'test-token-0123456789abcdef';

export const status = (overrides: Partial<BackendStatus> = {}): BackendStatus => ({
  version: '0.8.0',
  api: '7.1.0',
  time_zone: 'Asia/Kolkata',
  user_name: 'Priya',
  llm: { key_present: true, key_env: 'ANTHROPIC_API_KEY', default_model: 'claude-sonnet' },
  cost_today_usd: '0.4213',
  today: '2026-12-26',
  ...overrides,
});

const item = (
  overrides: Partial<SettingItem> & Pick<SettingItem, 'name' | 'label' | 'kind'>,
): SettingItem => ({
  group: 'General',
  value: null,
  source: 'default',
  applies: 'now',
  editable: true,
  locked_reason: null,
  ...overrides,
});

export const settingsView = (): SettingsView => ({
  config_file: 'C:/lumi/config.toml',
  precedence: [
    'Command line (--set)',
    'Environment variable',
    '.env file',
    'Settings file (config.toml)',
    'Built-in default',
  ],
  file_problem: null,
  settings: [
    item({ name: 'user_name', label: 'Your name', kind: 'text', value: 'Priya', source: 'file' }),
    item({
      name: 'timezone',
      label: 'Time zone',
      kind: 'text',
      value: 'Asia/Kolkata',
      source: '.env',
      editable: false,
    }),
    item({
      name: 'port',
      label: 'Port',
      kind: 'integer',
      value: 8765,
      min: 1,
      max: 65535,
      applies: 'restart',
    }),
    item({
      name: 'host',
      label: 'Host',
      kind: 'text',
      value: '127.0.0.1',
      applies: 'restart',
      editable: false,
      locked_reason: 'Lumi only listens on this computer.',
    }),
    item({ name: 'trash_days', label: 'Days in the trash', kind: 'integer', value: 30, min: 1, max: 365 }),
    item({
      name: 'anthropic_api_key',
      label: 'Anthropic API key',
      kind: 'secret',
      value: null,
      editable: false,
      present: true,
      group: 'Models',
    }),
  ],
});
