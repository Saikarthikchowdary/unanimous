import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { ApiProblem } from '../../api/problems';

/**
 * How the link to the backend is doing. Each state looks different on screen:
 *  connected (green) · slow (amber) · reconnecting (amber) · unauthorized (amber) · unreachable (rose)
 */
export type Health = 'unknown' | 'connected' | 'slow' | 'reconnecting' | 'unauthorized' | 'unreachable';

export interface ConnectionState {
  origin: string | null;
  token: string | null;
  health: Health;
  connectedSince: number | null;
  lastOkAt: number | null;
  lastProblem: ApiProblem | null;
  failuresInARow: number;
}

export const initialConnection = (origin: string | null, token: string | null): ConnectionState => ({
  origin,
  token,
  health: 'unknown',
  connectedSince: null,
  lastOkAt: null,
  lastProblem: null,
  failuresInARow: 0,
});

const slice = createSlice({
  name: 'connection',
  initialState: initialConnection(null, null),
  reducers: {
    connected: {
      prepare: (payload: { origin: string; token: string; at?: number }) => ({
        payload: { ...payload, at: payload.at ?? Date.now() },
      }),
      reducer(state, action: PayloadAction<{ origin: string; token: string; at: number }>) {
        state.origin = action.payload.origin;
        state.token = action.payload.token;
        state.health = 'connected';
        state.connectedSince = action.payload.at;
        state.lastOkAt = action.payload.at;
        state.lastProblem = null;
        state.failuresInARow = 0;
      },
    },
    tokenForgotten(state) {
      state.token = null;
      state.health = 'unknown';
      state.connectedSince = null;
    },
    /** Every API answer reports here, so the whole app knows how the link is doing. */
    reported(state, action: PayloadAction<{ at: number; problem?: ApiProblem }>) {
      const { problem, at } = action.payload;
      if (!problem) {
        if (state.health !== 'connected') state.connectedSince = at;
        state.health = 'connected';
        state.lastOkAt = at;
        state.lastProblem = null;
        state.failuresInARow = 0;
        return;
      }
      switch (problem.kind) {
        case 'unreachable':
          state.failuresInARow += 1;
          // One miss while things were fine: say we are reconnecting. A second one: not reachable.
          state.health =
            state.health === 'connected' && state.failuresInARow < 2 ? 'reconnecting' : 'unreachable';
          state.lastProblem = problem;
          break;
        case 'timeout':
          state.health = 'slow';
          state.lastProblem = problem;
          break;
        case 'unauthorized':
          state.health = 'unauthorized';
          state.lastProblem = problem;
          break;
        default:
          // The backend answered (with a refusal about the request itself): the link is fine.
          state.health = 'connected';
          state.lastOkAt = at;
          state.failuresInARow = 0;
      }
    },
  },
});

export const { connected, tokenForgotten, reported } = slice.actions;
export const connectionReducer = slice.reducer;
