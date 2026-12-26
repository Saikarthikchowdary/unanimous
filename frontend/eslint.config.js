import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist', 'node_modules', 'coverage', 'playwright-report'] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    files: ['**/*.{ts,tsx}'],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { 'react-hooks': reactHooks, 'react-refresh': reactRefresh },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      // Ground rule: nothing is logged that could hold the token. Use the API layer's messages instead.
      'no-console': ['error', { allow: ['warn', 'error'] }],
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      // Ground rule: no libraries the brief forbids.
      'no-restricted-imports': [
        'error',
        {
          paths: [
            'axios',
            'lodash',
            'moment',
            'luxon',
            'date-fns',
            'uuid',
            'socket.io-client',
            'xstate',
            'framer-motion',
            'rrule',
            '@mui/material',
            'antd',
            '@chakra-ui/react',
            'bootstrap',
            'tailwindcss',
          ],
        },
      ],
    },
  },
);
