import { createSlice, type PayloadAction } from '@reduxjs/toolkit';

export type ThemeChoice = 'light' | 'dark' | 'system';

const THEME_KEY = 'lumi.theme';

export function loadTheme(): ThemeChoice {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === 'light' || value === 'dark' || value === 'system' ? value : 'system';
  } catch {
    return 'system';
  }
}

export function saveTheme(theme: ThemeChoice): void {
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* storage off: the choice lasts until the page closes */
  }
}

const slice = createSlice({
  name: 'ui',
  initialState: { theme: 'system' as ThemeChoice },
  reducers: {
    themeChosen(state, action: PayloadAction<ThemeChoice>) {
      state.theme = action.payload;
    },
  },
});

export const { themeChosen } = slice.actions;
export const uiReducer = slice.reducer;
