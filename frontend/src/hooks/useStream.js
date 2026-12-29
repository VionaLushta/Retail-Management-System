import {useEffect, useState} from 'react';

export function useStream(user, demo, enabled) {
  const [connection, setConnection] = useState('Disconnected');
  const [notificationRevision, refreshNotifications] = useState(0);
  const [revision, refresh] = useState(0);
  useEffect(() => {
    if (!user || demo || !window.WebSocket || (!enabled && import.meta.env?.VITE_STREAM_ENABLED !== 'true' &&
      !document.querySelector('meta[name="retail-stream"][content="enabled"]'))) return;
    let closed=false, socket, retry, heartbeat, debounce, attempt=0, synced=false;
    const seen=new Set();
    let notifications=false;
    function notify(topic) {
      if (!topic || topic==='retail.notifications') notifications=true;
      if (!debounce) debounce=setTimeout(()=>{
        debounce=null;
        if (notifications) refreshNotifications(n=>n+1);
        notifications=false;
        refresh(n=>n+1);
      },400);
    }
    function connect() {
      if (closed) return;
      socket=new window.WebSocket((window.location.protocol==='https:'?'wss://':'ws://') + window.location.host + '/api/stream/ws');
      const watch=()=>{
        clearTimeout(heartbeat);
        heartbeat=setTimeout(()=>{setConnection('Delayed'); socket.close();},35000);
      };
      watch();
      socket.onmessage=e=>{
        if (closed) return;
        let message;
        try {message=JSON.parse(e.data);} catch {socket.close(); return;}
        watch();
        if (message.type!=='sync') attempt=0;
        setConnection(message.online ? 'Live' : 'Offline');
        if (message.type==='sync') {
          if (synced) notify();
          synced=true;
        }
        for (const item of message.events||[]) {
          if (seen.has(item.id)) continue;
          seen.add(item.id);
          if(seen.size>1000) seen.delete(seen.values().next().value);
          notify(item.topic);
        }
      };
      socket.onerror=()=>socket.close();
      socket.onclose=event=>{
        clearTimeout(heartbeat);
        if (closed) return;
        setConnection('Disconnected');
        // Stop on policy denial or after six consecutive unsuccessful reconnects.
        if (event.code===1008 || attempt>=6) return;
        retry=setTimeout(connect,Math.min(30000,1000*2**attempt++));
      };
    }
    connect();
    return ()=>{
      closed=true;
      clearTimeout(retry); clearTimeout(heartbeat); clearTimeout(debounce);
      socket?.close();
      setConnection('Disconnected');
    };
  },[user?.user_id,user?.role,demo,enabled]);
  return {connection,revision,notificationRevision,enabled};
}
