/**
 * Models, assistants and what they cost. All prices and costs arrive as exact decimal text.
 * Changing a model is checked first (GET /llm/check): the backend says what would stop the change
 * (errors) and what needs a yes (warnings: a stronger or dearer model). The UI never guesses.
 */
import { lumiApi } from './lumiApi';
import type {
  AssistantInfo,
  DefaultModelView,
  LlmModel,
  LlmProvider,
  LlmRequest,
  LlmSettings,
  SwitchCheck,
  UsageReport,
} from './types';

export interface UsageQuery {
  since?: string;
  until?: string;
  group_by?: 'model' | 'provider' | 'assistant' | 'purpose' | 'day' | 'status';
}

export const llmApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listProviders: build.query<LlmProvider[], void>({
      query: () => ({ path: '/api/v2/llm/providers' }),
      providesTags: ['Model'],
    }),
    listModels: build.query<LlmModel[], void>({
      query: () => ({ path: '/api/v2/llm/models' }),
      providesTags: ['Model'],
    }),
    getDefaultModel: build.query<DefaultModelView, void>({
      query: () => ({ path: '/api/v2/llm/default-model' }),
      providesTags: ['Model'],
    }),
    checkModel: build.query<SwitchCheck, { model: string; assistant?: string }>({
      query: ({ model, assistant }) => ({ path: '/api/v2/llm/check', query: { model, assistant } }),
      keepUnusedDataFor: 0,
    }),
    setDefaultModel: build.mutation<
      { default_model: string; previous: string; warnings: { message: string }[] },
      { model: string; confirm: boolean }
    >({
      query: (body) => ({ path: '/api/v2/llm/default-model', method: 'PUT', body }),
      invalidatesTags: ['Model', 'Assistant', 'Status'],
    }),
    getLlmSettings: build.query<LlmSettings, void>({
      query: () => ({ path: '/api/v2/llm/settings' }),
    }),
    listAssistants: build.query<AssistantInfo[], void>({
      query: () => ({ path: '/api/v2/assistants' }),
      providesTags: ['Assistant'],
    }),
    setAssistantModel: build.mutation<unknown, { name: string; model: string | null; confirm: boolean }>({
      query: ({ name, model, confirm }) => ({
        path: `/api/v2/assistants/${encodeURIComponent(name)}/model`,
        method: 'PUT',
        body: { model, confirm },
      }),
      invalidatesTags: ['Assistant', 'Model'],
    }),
    getUsage: build.query<UsageReport, UsageQuery>({
      query: (q) => ({ path: '/api/v2/llm/usage', query: { ...q } }),
      providesTags: ['Usage'],
    }),
    listRequests: build.query<LlmRequest[], { conversation_id?: string; limit?: number }>({
      query: ({ conversation_id, limit = 50 }) => ({
        path: '/api/v2/llm/requests',
        query: { conversation_id, limit },
      }),
      providesTags: ['Usage'],
    }),
    getRequest: build.query<LlmRequest, string>({
      query: (id) => ({ path: `/api/v2/llm/requests/${encodeURIComponent(id)}` }),
    }),
    /** every model call of one reply, with every try (for "Show cost detail") */
    getRequests: build.query<LlmRequest[], string[]>({
      queryFn: async (ids, _api, _extra, baseQuery) => {
        const results = await Promise.all(
          ids.map((id) => baseQuery({ path: `/api/v2/llm/requests/${encodeURIComponent(id)}` })),
        );
        const failed = results.find((r) => r.error);
        if (failed?.error) return { error: failed.error };
        return { data: results.map((r) => r.data as LlmRequest) };
      },
    }),
  }),
});

export const {
  useListProvidersQuery,
  useListModelsQuery,
  useGetDefaultModelQuery,
  useLazyCheckModelQuery,
  useSetDefaultModelMutation,
  useGetLlmSettingsQuery,
  useListAssistantsQuery,
  useSetAssistantModelMutation,
  useGetUsageQuery,
  useListRequestsQuery,
  useGetRequestQuery,
  useGetRequestsQuery,
} = llmApi;
