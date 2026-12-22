import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { PageHeading, ResourceState } from '../components/UI';

export default function AccountSecurity() {
  const { api, user } = useApp();
  const [state, setState] = useState({ loading: true });
  const [revision, refresh] = useState(0);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true });
    api.activeSessions(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data });
    }).catch(error => {
      if (!controller.signal.aborted) setState({ error: error.message });
    });
    return () => controller.abort();
  }, [api, revision]);

  async function revoke() {
    setBusy(true);
    setFeedback(null);
    try {
      await api.revokeOtherSessions();
      setConfirm(false);
      setFeedback({ message: 'Other sessions signed out.' });
      refresh(value => value + 1);
    } catch (error) {
      setFeedback({ message: error.message, error: true });
    } finally {
      setBusy(false);
    }
  }

  const time = value => value ? new Date(value).toLocaleString() : 'Unavailable';
  return <div>
    <PageHeading title="Account security" description="Review your profile and active sessions."/>
    <section className="panel">
      <h2>Profile</h2>
      <p><strong>{user.first_name} {user.last_name}</strong><br/>{user.email}</p>
      <Link className="button secondary" to="/change-password">Change password</Link>
    </section>
    <section className="panel">
      <h2>Active sessions</h2>
      <ResourceState state={{ ...state, retry: () => refresh(value => value + 1) }}>
        {state.data?.length ? <div className="admin-table-scroll" tabIndex={0} role="region" aria-label="Active sessions">
          <table className="data-table"><thead><tr><th scope="col">Session</th><th scope="col">Signed in</th><th scope="col">Expires</th></tr></thead>
            <tbody>{state.data.map((session, index) => <tr key={index}><th scope="row">{session.current ? 'This session' : 'Other session'}</th>
              <td>{time(session.started_at)}</td><td>{time(session.expires_at)}</td></tr>)}</tbody>
          </table>
        </div> : <p>No active sessions found.</p>}
      </ResourceState>
      {state.data?.some(session => !session.current) && <div className="admin-session-actions">
        {confirm ? <><p>Sign out of all other sessions for this account?</p><button className="button danger" disabled={busy} onClick={revoke}>Confirm sign-out</button>
          <button className="button secondary" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button></> :
          <button className="button secondary" onClick={() => setConfirm(true)}>Sign out other sessions</button>}
      </div>}
      {feedback && <p role={feedback.error ? 'alert' : 'status'} className={feedback.error ? 'field-error' : 'success-box'}>{feedback.message}</p>}
    </section>
    <SecurityActivity api={api} revision={revision}/>
  </div>;
}

function SecurityActivity({ api, revision }) {
  const [state, setState] = useState({ loading: true });
  const [retry, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true });
    api.securityAudit(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data });
    }).catch(error => {
      if (!controller.signal.aborted) setState({ error: error.status === 503
        ? 'Persistent security activity is unavailable on this backend.' : error.message });
    });
    return () => controller.abort();
  }, [api, revision, retry]);
  const labels = { login: 'Sign-in', logout: 'Sign-out', revoke_other_sessions: 'Other sessions revoked', role_changed: 'Role changed' };
  return <section className="panel">
    <h2>Recent security activity</h2>
    <ResourceState state={{ ...state, retry: () => refresh(value => value + 1) }}>
      {state.data?.length ? <div className="admin-table-scroll" tabIndex={0} role="region" aria-label="Security activity">
        <table className="data-table"><thead><tr><th scope="col">Action</th><th scope="col">Actor</th><th scope="col">Account</th><th scope="col">Time</th><th scope="col">Role change</th></tr></thead>
          <tbody>{state.data.map((event, index) => <tr key={index}>
            <th scope="row">{labels[event.action] ?? event.action}</th><td>#{event.actor_id}</td><td>#{event.entity_id}</td>
            <td>{new Date(event.occurred_at).toLocaleString()}</td><td>{event.previous_role ? event.previous_role + ' → ' + event.new_role : '—'}</td>
          </tr>)}</tbody>
        </table>
      </div> : <p>No security activity recorded.</p>}
    </ResourceState>
  </section>;
}
