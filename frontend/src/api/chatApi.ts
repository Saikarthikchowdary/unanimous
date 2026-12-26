/**
 * Reading conversations. Sending a message is not here: it streams (see features/chat/useChatStream).
 * Reading needs no model, so it works with no key and offline from the internet.
 */
import { lumiApi } from './lumiApi';
import type { Conversation, ConversationDetail } from './types';

export const chatApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listConversations: build.query<Conversation[], void>({
      query: () => ({ path: '/api/v2/conversations', query: { limit: 100 } }),
      providesTags: ['Conversation'],
    }),
    getConversation: build.query<ConversationDetail, string>({
      query: (id) => ({ path: `/api/v2/conversations/${encodeURIComponent(id)}` }),
      providesTags: (_r, _e, id) => [{ type: 'Conversation', id }],
    }),
  }),
});

export const { useListConversationsQuery, useGetConversationQuery } = chatApi;
