import React, { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { PageHeading } from '../components/UI';
import SearchAutocomplete from '../components/SearchAutocomplete';
import { assignableRoles, roles } from '../services/policy';

export default function ChangeAccountRole() {
  const { accountApi, user } = useApp();
  const navigate = useNavigate();
  const { state } = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [updated, setUpdated] = useState(null);
  const [emailQuery, setEmailQuery] = useState(state?.email || '');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const email = data.get('email');
    setError('');
    setUpdated(null);
    if (email === user.email) {
      setError('You cannot change your own role.');
      return;
    }
    setBusy(true);
    try {
      setUpdated(await accountApi.changeAccountRole({ email, role: data.get('role') }));
    } catch (failure) {
      setError(failure.status === 404 ? 'No account found for this email address.' : failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <Link className="back-link" to="/app/users">Back to Team Accounts</Link>
    <PageHeading title="Change account role" description="Changing an account’s role signs that user out."/>
    <section className="panel account-management-form">
      <form onSubmit={submit}>
        <fieldset disabled={busy}>
          <label>Account email
            <SearchAutocomplete resource="accounts" label="Account email" type="email" name="email"
              placeholder="Search name, email or ID" value={emailQuery} onChange={setEmailQuery}
              maxLength={255} required disabled={busy} onSelect={account => setEmailQuery(account.email)}
              onViewAll={term => navigate('/app/users', { state: { accountSearch: term } })}/>
          </label>
          <label>New role<select name="role" defaultValue="" required>
            <option value="" disabled>Select a role</option>
            {assignableRoles.map(value => <option value={value} key={value}>{roles[value].title}</option>)}
          </select></label>
          <button className="button primary">{busy ? 'Saving...' : 'Save role'}</button>
        </fieldset>
      </form>
      {error && <p role="alert" className="field-error">{error}</p>}
      {updated && <p role="status" className="notice">{updated.email} now has the {roles[updated.role].title} role.</p>}
    </section>
  </>;
}
