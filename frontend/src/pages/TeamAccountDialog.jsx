import React, { useRef, useState } from 'react';
import { Modal } from '../components/UI';
import { useApp } from '../contexts/AppContext';

export const teamRoles = ['super_admin', 'supervisor', 'expense_manager', 'customer'];

export default function TeamAccountDialog({ row, deactivate, onClose, onSaved }) {
  const { accountApi } = useApp();
  const saving = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault();
    if (saving.current) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      if (deactivate) await accountApi.deactivateTeamAccount(row.user_id);
      else await accountApi.updateTeamAccount(row.user_id, {
        first_name: values.first_name.trim(), last_name: values.last_name.trim(),
        email: values.email.trim(), role: values.role, is_active: true,
      });
      onSaved(deactivate ? 'Account deactivated.' : 'Account updated.');
    } catch (failure) {
      setError(failure.status === 409 ? 'The account could not be changed. Check for a duplicate email or refresh the list.' : failure.message);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  return <Modal title={deactivate ? 'Deactivate account?' : row.is_active ? 'Edit account' : 'Reactivate account'}
    onClose={() => { if (!saving.current) onClose(); }}>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        {deactivate ? <p>Deactivate {row.email}? This ends their sessions and prevents sign-in. Linked records are preserved.</p> : <>
          <label>First name<input name="first_name" defaultValue={row.first_name} maxLength={100} required/></label>
          <label>Last name<input name="last_name" defaultValue={row.last_name} maxLength={100} required/></label>
          <label>Email<input name="email" type="email" defaultValue={row.email} maxLength={255} required/></label>
          <label>Role<select name="role" defaultValue={row.role}>{teamRoles.map(role =>
            <option key={role} value={role}>{role}</option>)}</select></label>
        </>}
        <div className="modal-actions">
          <button className="button secondary" type="button" onClick={onClose}>Cancel</button>
          <button className={`button ${deactivate ? 'danger' : 'primary'}`}>
            {busy ? 'Saving…' : deactivate ? 'Deactivate account' : row.is_active ? 'Save changes' : 'Reactivate account'}
          </button>
        </div>
      </fieldset>
      {error && <p role="alert" className="field-error">{error}</p>}
    </form>
  </Modal>;
}
