import { router, useLocalSearchParams } from 'expo-router';
import { useEffect } from 'react';

import { useLoad } from '../../data/api';
import { Split, useWide } from '../../ui';
import { HubGate } from '../common/HubGate';
import { ConversationDetail } from './ConversationDetail';
import { ConversationList } from './ConversationList';
import { useLive } from './live';

/** Conversations: the list, and the open one beside it (wide) or on its own (phone). The open one is in the URL. */
export function ConversationsScreen() {
  return <HubGate><Inner /></HubGate>;
}

function Inner() {
  const { id, q } = useLocalSearchParams<{ id?: string; q?: string }>();
  const wide = useWide();
  const list = useLoad((api) => api.conversations(100, 'spoken'), 'convs', 15000);
  const live = useLive();
  const liveKey = live.map((l) => `${l.id}:${l.state}`).join();
  useEffect(() => { list.reload(); }, [liveKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = id ? Number(id) : null;
  const shown = chosen ?? (wide ? list.data?.[0]?.id ?? null : null);
  const open = (cid: number) => (wide ? router.setParams({ id: String(cid) }) : router.push(`/conversations/${cid}`));
  const back = () => (router.canGoBack() ? router.back() : router.replace('/conversations'));
  return (
    <Split
      showDetail={chosen !== null}
      list={<ConversationList key={q ?? ""} rows={list.data} live={live} error={list.error} selected={shown} onOpen={open} refreshing={list.loading} onRefresh={list.reload} initialQ={q ?? ''} />}
      detail={shown !== null ? <ConversationDetail key={shown} id={shown} onBack={back} onOpen={open} /> : null}
    />
  );
}
