import React, { useState } from 'react';
import { Building2, Plus, Truck } from 'lucide-react';
import { Link } from 'react-router-dom';
import municipalities from '../../services/kosovo-municipalities.json';
import boundaries from './kosovo-boundaries.json';
import { Badge, destination, EmptyState, Filters, location, mapLink, Panel, Table } from './ui';

export function CourierSelect({ couriers, recommended }) {
  return <label>Courier company<select name="courier_id" required defaultValue={recommended ?? ''}>
    <option value="" disabled>Select a courier</option>
    {couriers.map(courier => <option key={courier.courier_id} value={courier.courier_id}>{courier.name}{courier.courier_id === recommended ? ' (recommended)' : ''}</option>)}
  </select></label>;
}

const canonical = value => value?.toLocaleLowerCase('sq') ?? '';
const ordered = [...municipalities].sort((a, b) => a.localeCompare(b, 'sq'));

export function Network({ data, section, busy, mutate, query, setQuery }) {
  const [selected, setSelected] = useState('');
  const [coverage, setCoverage] = useState('');
  const [adding, setAdding] = useState(false);
  const byMunicipality = new Map(ordered.map(name => [canonical(name), []]));
  for (const zone of data.zones) if (zone.country === 'Kosovo') byMunicipality.get(canonical(zone.city))?.push(zone);
  const covered = Array.from(byMunicipality.values()).filter(zones => zones.length).length;
  const matches = value => canonical(value).includes(canonical(query.trim()));
  if (section === 'couriers') {
    const companies = data.couriers.filter(courier => matches(courier.name));
    return <>
      <Filters query={query} onQuery={setQuery} placeholder="Search courier companies">
        <button className="lg-button primary" onClick={() => setAdding(value => !value)} aria-expanded={adding}><Plus size={17}/> Add company</button>
      </Filters>
      {adding && <Panel title="New courier company"><form className="lg-inline-form" onSubmit={event => {
        event.preventDefault();
        const name = new FormData(event.currentTarget).get('name').trim();
        if (name) void mutate('couriers', { name }, undefined, () => setAdding(false));
      }}><label>Company name<input name="name" maxLength={120} required/></label><button className="lg-button primary" disabled={busy}>Save company</button></form></Panel>}
      {companies.length ? <div className="lg-card-grid">{companies.map(company => {
        const zones = data.zones.filter(zone => zone.courier_id === company.courier_id && zone.country === 'Kosovo');
        return <article className="lg-panel lg-company" key={company.courier_id}><span className="lg-metric-icon"><Truck size={21}/></span>
          <h2>{company.name}</h2><Badge status={zones.length ? 'covered' : 'uncovered'}>{zones.length ? zones.length + ' coverage areas' : 'No coverage'}</Badge>
          <p>{zones.map(zone => zone.city).join(', ') || 'Assign a municipality to enable dispatch.'}</p>
          <Link className="lg-text-link" to="/logistics-manager/zones">Manage coverage</Link>
        </article>;
      })}</div> : <Panel><EmptyState title="No courier companies found" icon={Building2}>Add a company or change the search.</EmptyState></Panel>}
      <p className="lg-muted">Courier contacts and performance metrics require additional courier data.</p>
    </>;
  }
  const names = ordered.filter(name => matches(name) && (!coverage || Boolean(byMunicipality.get(canonical(name)).length) === (coverage === 'covered')));
  return <>
    <div className="lg-dashboard-grid">
      <Panel title="Kosovo coverage map" description={covered + ' of 38 municipalities covered'}>
        <svg className="lg-geo" viewBox="0 0 470 470" role="group" aria-label="Municipality coverage map">
          {ordered.map(name => {
            const hasCourier = byMunicipality.get(canonical(name)).length > 0;
            return <path key={name} d={boundaries[name]} fillRule="evenodd" data-covered={hasCourier} role="button" tabIndex={0}
              aria-pressed={selected === name} aria-label={name + (hasCourier ? ', covered' : ', no courier')}
              onClick={() => setSelected(name)} onKeyDown={event => {
                if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(name); }
              }}><title>{name}</title></path>;
          })}
        </svg>
        <MapCredit/>
        <div className="lg-legend"><Badge status="covered">Covered</Badge><Badge status="uncovered">No courier</Badge></div>
      </Panel>
      <Panel title="Assign coverage" description="Link a registered company to a Kosovo municipality.">
        <form className="lg-form" onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void mutate('zones', { courier_id: Number(fields.get('courier_id')), country: 'Kosovo', city: selected });
        }}><CourierSelect couriers={data.couriers}/>
          <label>Municipality<select required value={selected} onChange={event => setSelected(event.target.value)}><option value="">Select a municipality</option>{ordered.map(name => <option key={name}>{name}</option>)}</select></label>
          <button className="lg-button primary" disabled={busy || !data.couriers.length}><Plus size={16}/> Add coverage zone</button>
        </form>
        {!data.couriers.length && <Link className="lg-text-link" to="/logistics-manager/couriers">Add a courier company</Link>}
      </Panel>
    </div>
    <Panel title="Municipality directory">
      <Filters query={query} onQuery={setQuery} placeholder="Search municipalities"><label>Coverage<select value={coverage} onChange={event => setCoverage(event.target.value)}><option value="">All municipalities</option><option value="covered">Covered</option><option value="uncovered">No courier</option></select></label></Filters>
      <Table caption="Municipality coverage" columns={['Municipality', 'Coverage', 'Assigned couriers', 'Action']} rows={names} render={name => {
        const zones = byMunicipality.get(canonical(name));
        return <tr key={name}><th scope="row">{name}</th><td><Badge status={zones.length ? 'covered' : 'uncovered'}>{zones.length ? 'Covered' : 'No courier'}</Badge></td>
          <td>{zones.map(zone => zone.name).join(', ') || '—'}</td><td><button className="lg-button secondary compact" onClick={() => setSelected(name)}>Select municipality</button></td></tr>;
      }}/>
    </Panel>
  </>;
}

function MapCredit() {
  return <p className="lg-map-credit">Boundary data ? OpenStreetMap contributors and Wambacher ? <a href="https://www.geoboundaries.org/api/current/gbOpen/XKX/ADM2/" target="_blank" rel="noreferrer">geoBoundaries</a> ? <a href="https://creativecommons.org/licenses/by-sa/2.0/" target="_blank" rel="noreferrer">CC BY-SA 2.0</a></p>;
}

const project = row => [(Number(row.delivery_longitude) - 19.98) * 249, (43.31 - Number(row.delivery_latitude)) * 340];
const visiblePin = row => location(row) && project(row).every(value => value >= 0 && value <= 470);

export function DeliveryMap({ rows, coverage }) {
  const [selected, setSelected] = useState('');
  const destinations = rows.filter(row => row.country === 'Kosovo');
  const pinned = destinations.filter(visiblePin);
  const current = pinned.find(row => row.order_id === selected);
  const coveredNames = new Set(coverage?.zones?.filter(zone => zone.country === 'Kosovo').map(zone => canonical(zone.city)));
  return <div className="lg-dashboard-grid">
    <Panel title="Delivery destinations" description="Customer-provided address pins on this page ? no live courier tracking">
      <svg className="lg-geo lg-destinations" viewBox="0 0 470 470" role="group" aria-label="Delivery destination map">
        {ordered.map(name => <path key={name} d={boundaries[name]} fillRule="evenodd" data-covered={coveredNames.has(canonical(name))}><title>{name}</title></path>)}
        {pinned.map(row => {
          const [x, y] = project(row);
          return <circle key={row.order_id} cx={x} cy={y} r={9} role="button" tabIndex={0}
            aria-label={'Destination for order ' + row.order_id} aria-pressed={selected === row.order_id} onClick={() => setSelected(row.order_id)}
            onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(row.order_id); } }}/>;
        })}
      </svg>
      <MapCredit/>
      <div className="lg-legend">{coverage ? <Badge status="covered">Courier coverage</Badge> : <span className="lg-muted">Coverage data unavailable</span>}<Badge status="processing">Saved address pin</Badge></div>
      {current && <p className="lg-map-selection"><strong>Order #{current.order_id}</strong> ? {destination(current)} ? <a href={mapLink(current)} target="_blank" rel="noreferrer">Open in OpenStreetMap</a></p>}
      {!pinned.length && <p className="lg-map-selection lg-muted">No destination pins on this page.</p>}
    </Panel>
    <Panel title="Destination directory" description="Saved delivery addresses for the current shipment page." action={<Link className="lg-text-link" to="/logistics-manager/zones">View coverage</Link>}>
      <Table caption="Shipment destinations" columns={['Order', 'Address', 'Location']} rows={destinations} render={row => <tr key={row.order_id}><th scope="row">#{row.order_id}</th><td>{destination(row)}</td><td>{location(row) ? <a href={mapLink(row)} target="_blank" rel="noreferrer">Address pin</a> : 'Address only'}</td></tr>}/>
    </Panel>
  </div>;
}
