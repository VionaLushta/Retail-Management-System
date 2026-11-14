# Faza 3A: backup dhe sigurimi i PostgreSQL — vetem per shqyrtim

Data e analizes: 2026-10-28, Europe/Warsaw.

**Asnje komande ndryshuese ne kete dokument nuk eshte ekzekutuar.** Nuk eshte
krijuar backup i ri, kryer restore, krijuar rol, dhene/revokuar privilegj ose
krijuar perdorues ne `users`. Kodi i backend-it, frontend-i dhe skriptet e
importimit nuk jane ndryshuar. Ky dokument nuk autorizon ekzekutimin e hapave.

## 1. Gjendja e verifikuar

PostgreSQL 18.4; databaza `retail_management_db`, skema `public`.

| Tabela | Rekorde |
| --- | ---: |
| users | 0 |
| customers | 4369 |
| products | 4070 |
| invoices | 25851 |
| invoice_items | 538438 |
| payments | 0 |
| payment_documents | 0 |

Ka 7 tabela dhe 7 identity sequences. FK-te u kontrolluan me anti-join: zero
rekorde te palidhura ne te 8 lidhjet. Gjashtedhjete constraints jane ne inventar;
asnje constraint nuk eshte i pavaliduar, asnje indeks invalid/not-ready dhe
asnje shkelje e 6 CHECK constraints nuk u gjet. Nuk eshte thirrur `nextval`.
Fingerprint-et e te gjitha rreshtave, metadata e kolonave, constraints, indekseve
dhe gjendja e sequences jane ruajtur per krahasimin para/pas.

Roli i konfiguruar eshte administrativ: SUPERUSER, CREATEDB, CREATEROLE,
REPLICATION dhe BYPASSRLS; ai zoteron 7 tabelat dhe 7 sequences. Emri dhe
kredencialet nuk riprodhohen ketu. Backend-i e refuzon per operacionet normale.
Nuk u gjet rol login i kufizuar; emrat e propozuar me poshte nuk ekzistojne.

Privilegjet nga PUBLIC:

- CONNECT dhe TEMPORARY ne databazen e projektit. Te njejtat privilegje gjenden
  edhe ne databaza te tjera te cluster-it; ato nuk do te ndryshohen ne heshtje.
- USAGE, por jo CREATE, ne skemen `public`.
- Asnje grant PUBLIC ne tabelat, kolonat ose sequences e projektit.
- Asnje grant jo-pronar ne tabelat/sequences e projektit; asnje default ACL i
  pershtatur. Asnje funksion i skemes se aplikacionit ose SECURITY DEFINER
  jo-sistemik nuk u gjet. Funksionet e sistemit nuk jane hequr ose ndryshuar.

Serveri ka `listen_addresses='*'`, porten 5432, SSL off dhe
`password_encryption='scram-sha-256'`. HBA i lexuar permban rregulla lokale dhe
loopback IPv4/IPv6 me SCRAM dhe pa gabime parsimi. Kjo **nuk provon ekspozim ne
internet**; nuk u krye prove lidhjeje nga rrjeti. Backend-i vete mbetet loopback.

## 2. Rreziqet dhe vendimet

| Niveli | Gjetja | Veprimi minimal i propozuar |
| --- | --- | --- |
| I larte | Nuk ekziston backup pas importimit te plote | Krijo dhe verifiko nje backup te ri, pas miratimit, para ndryshimit te ACL-ve |
| I larte | Kredencialet lokale jane administrative | Rol i dedikuar SELECT-only; mos i perdor kredencialet e importuesit per API |
| Mesatar | PUBLIC TEMPORARY lejon tabela te perkohshme | Revokim i TEMP nga PUBLIC ne databazen e projektit, me miratim te vecante per ndikimin te perdoruesit e tjere |
| Mesatar | PUBLIC CONNECT/TEMP ne databaza te tjera | Kufizo HBA per rolet e reja te databaza e projektit; mos pretendo izolim cluster-wide vetem nga GRANT ne nje databaze |
| Mesatar | Listen ne te gjitha adresat, pa TLS | Per zhvillim lokal propozo `listen_addresses='localhost'`; ndryshimi kerkon miratim dhe restart te planifikuar |
| Mesatar | Kontrolli aktual ne backend nuk auditon te gjitha llojet e ACL-ve | Plani i pranimit kontrollon edhe TEMP, MAINTAIN, grantet ne kolona, sequences, pronaret dhe cdo SET ROLE; asnje refactoring tani |
| Mesatar | Roli bootstrap nuk mund te kufizohet nga ACL vetem ne nje rekord | NOLOGIN si fillim, dritare e shkurter perdorimi, mjet i kontrolluar SERIALIZABLE, revokim pas perdorimit |

Nuk ka privilegj te vecante GRANT per ALTER/DROP te tabeles: keto lidhen me
pronesine dhe rolet perkatese. Roli i ri nuk duhet te jete pronar ose anetar i
nje roli pronar. NOINHERIT nuk e ndalon vetvetiu SET ROLE. REVOKE nga nje rol nuk
e mbizoteron nje grant PUBLIC: PostgreSQL nuk ka ACL negative per ta perjashtuar
vetem ate rol. [Dokumentacioni i privilegjeve](https://www.postgresql.org/docs/18/ddl-priv.html).

## 3. Backup: inventari dhe komandat e propozuara

Ne folderin ekzistues `C:\Users\Lenovo\RetailManagementBackups` u gjet vetem:

`retail_management_db_pre_import_20261027_235810.backup` — 20 884 bytes.

SHA-256 perputhet me manifestin dhe `pg_restore --list` doli me kod 0. Arkivi
permban perkufizime dhe TABLE DATA per te 7 tabelat, por manifesti ka vetem 3
customers, 61 products, 5 invoices dhe 69 invoice_items. Pra, eshte backup i
vlefshem i **gjendjes se vjeter**, jo backup i importimit te plote. Nuk mjafton
si pike rikthimi per konfigurimin aktual.

**Vetem pas miratimit:** ne PowerShell perdor autentikim lokal te sigurt, p.sh.
PGPASSFILE te mbrojtur ose environment te furnizuar nga operatori. pg_dump nuk
lexon automatikisht `.env`. Mos vendos password ne URI/argumente/historikun e
terminalit; mos printo environment-in. Backup-i kryhet nga roli i autorizuar i
backup-it, jo nga roli runtime. Shembull komandash per shqyrtim:

```powershell
$backupDir = 'C:\Users\Lenovo\RetailManagementBackups'
$backup = Join-Path $backupDir ('retail_management_db_post_import_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [guid]::NewGuid().ToString('N') + '.backup')
if (Test-Path -LiteralPath $backup) { throw 'Refuse to overwrite existing backup.' }
& 'C:\Program Files\PostgreSQL\18\bin\pg_dump.exe' --no-password --format=custom --dbname=retail_management_db --file=$backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed; stop before privilege changes.' }
& 'C:\Program Files\PostgreSQL\18\bin\pg_restore.exe' --list $backup
if ($LASTEXITCODE -ne 0) { throw 'Archive verification failed.' }
Get-Item -LiteralPath $backup | Select-Object FullName,Length,CreationTime
Get-FileHash -LiteralPath $backup -Algorithm SHA256
```

Manifesti i ri duhet te ruaje daten me timezone, madhesine, SHA-256, versionet e
tools, statusin e leximit, inventarin e 7 TABLE dhe 7 TABLE DATA entries,
fingerprint-et e te dhenave dhe gjendjen e sequences. Ne rast shkrimesh
konkurruese, perdor nje snapshot te eksportuar READ ONLY edhe per pg_dump edhe
per fingerprint-et ose nje dritare te qete te miratuar; matjet e shkepusura ne
kohe nuk provojne barazi. `--list` nuk provon i vetem rikthimin e plote.

Mos perdor --schema-only, --data-only, --table ose --no-acl ne backup-in e plote.
pg_dump ruan objektet/te dhenat e databazes, jo krijimin e roleve te cluster-it
dhe sekretet e tyre. Role/ACL recovery dokumentohet vecmas ne kete plan; mos
ruaj password ne SQL ose ne Git. [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html).

Testi i rikthimit kerkon miratim tjeter: krijo nje databaze te re me emer unik,
mos mbishkruaj `retail_management_restore_test` ekzistuese dhe mos perdor kurre
`retail_management_db` si destinacion. Pas kontrollit te hash-it, krijo test DB
nga template0, rikthe vetem atje me `--single-transaction --exit-on-error`,
pastaj krahaso 7 tabelat, numrat e mesiperm, permbajtjen, PK/FK/UNIQUE/CHECK,
indekset dhe sequences. Dy format e njohura ekuivalente te CHECK arrays kerkojne
verifikim semantik, jo injorim te diferencave. Mos thirr nextval ne origjinale.
Mos fshi databazen e re testuese pa miratim.

## 4. Privilegjet minimale runtime

Roli i propozuar: `retail_api_runtime`. SELECT ne `users`, `customers`,
`products`, `invoices`, `invoice_items`; CONNECT ne databaze dhe USAGE ne public.
`auth.py` ka nevoje per password_hash vetem per verifikim, jo per ta kthyer ne
API. Sesionet ruhen ne memorie; login/logout nuk bejne INSERT ose UPDATE.
Kodi normal nuk lexon `payments` ose `payment_documents`: **asnje grant ne to**.
Testet e integritetit admin/diagnostike nuk jane arsye per grant runtime shtese.
Asnje grant sequences, MAINTAIN, krijimi objektesh, grant option ose anetaresim.

### SQL per shqyrtim — jo per ekzekutim tani

Kryhet vetem pas backup-it te ri te verifikuar dhe miratimit te ndikimit PUBLIC.
Emrat duhet te jene ende te lire; nese ekzistojne, ndalo dhe audito, mos adopto
ose rivendos role ekzistuese. Mos perdor nje super_admin aplikativ si rol DB.

```sql
BEGIN;
-- Ndikon te TE GJITHE rolet e ketij DB qe mbeshteten ne PUBLIC TEMP.
-- Para ekzekutimit identifiko dhe mirato cdo perjashtim per role te tjera.
REVOKE TEMPORARY ON DATABASE retail_management_db FROM PUBLIC;

CREATE ROLE retail_api_runtime
  NOLOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 10;
REVOKE ALL PRIVILEGES ON DATABASE retail_management_db FROM retail_api_runtime;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM retail_api_runtime;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM retail_api_runtime;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM retail_api_runtime;
GRANT CONNECT ON DATABASE retail_management_db TO retail_api_runtime;
GRANT USAGE ON SCHEMA public TO retail_api_runtime;
GRANT SELECT ON TABLE public.users, public.customers, public.products,
  public.invoices, public.invoice_items TO retail_api_runtime;
ALTER ROLE retail_api_runtime IN DATABASE retail_management_db
  SET default_transaction_read_only = on;
ALTER ROLE retail_api_runtime IN DATABASE retail_management_db
  SET search_path = pg_catalog, public;
ALTER ROLE retail_api_runtime IN DATABASE retail_management_db
  SET statement_timeout = '10s';
ALTER ROLE retail_api_runtime IN DATABASE retail_management_db
  SET lock_timeout = '3s';
COMMIT;
```

Read-only si setting eshte mbrojtje shtese, jo kufi sigurie me vete: nje perdorues
mund te ndryshoje setting-et e veta te sesionit. ACL duhet te ndaloje shkrimet
edhe kur read-only caktivizohet ne nje prove te izoluar.

Password-i furnizohet vetem me prompt te sigurt `\password retail_api_runtime`
ne psql nen SCRAM; mos perdor literal PASSWORD ne SQL. Vetem pas verifikimit te
privilegjeve, password-it dhe izolimit HBA, mirato `ALTER ROLE retail_api_runtime
LOGIN;`. Pastaj konfiguro API_PGUSER/API_PGPASSWORD lokalisht pa ndryshuar
kredencialet e importuesit. Asnje membership GRANT nuk parashikohet.

### Izolimi i lidhjeve: ndryshim konfigurimi i vecante, ende i pamiratuar

PUBLIC CONNECT ne databaza te tjera nuk hiqet nga REVOKE mbi rolin e ri. Mos
ndrysho ACL-te e projekteve te tjera ne kete faze. Per rolet e reja propozo
rregulla HBA te renditura **para** rregullave te pergjithshme te lejuara:

```text
host retail_management_db retail_api_runtime,retail_admin_bootstrap 127.0.0.1/32 scram-sha-256
host retail_management_db retail_api_runtime,retail_admin_bootstrap ::1/128 scram-sha-256
host all retail_api_runtime,retail_admin_bootstrap 0.0.0.0/0 reject
host all retail_api_runtime,retail_admin_bootstrap ::/0 reject
```

Nese perdoren Unix sockets, duhen edhe rregullat perkatese `local`; mos supozo
se rregullat TCP mbulojne sockets. Kerkohen miratim, kopje e konfigurimit dhe
verifikim i rregullit te pare perputhes, jo shtim ne fund te skedarit.
Propozo vecmas listen_addresses=localhost per kete instalim lokal; restart-i
prek edhe aplikacionet e tjera ne cluster. Asnje skedar konfigurimi nuk u editua.
[Renditja HBA](https://www.postgresql.org/docs/18/auth-pg-hba-conf.html).

## 5. Bootstrap i vecante: vetem plan

Roli `retail_admin_bootstrap` nuk eshte roli `super_admin` i aplikacionit.
Minimumi: CONNECT, USAGE public, SELECT users, dhe INSERT vetem ne kolonat
`first_name,last_name,email,password_hash,role,is_active`.
`created_at` perdor default; `user_id` eshte GENERATED ALWAYS AS IDENTITY.

**Korrigjim ndaj propozimit te vjeter ne README:** PostgreSQL 18 gjeneron vleren
e identity permes NextValueExpr pa kontroll te ACL-se se sequence; prandaj mos jep
USAGE/SELECT/UPDATE ne `users_user_id_seq` vetem per kete INSERT. `nextval()` i
thirrur shprehimisht eshte rruge tjeter dhe kerkon privilegje. Kjo mbeshtetet nga
[identity docs](https://www.postgresql.org/docs/18/ddl-identity-columns.html),
[ExecEvalNextValueExpr](https://raw.githubusercontent.com/postgres/postgres/REL_18_STABLE/src/backend/executor/execExprInterp.c)
dhe [kontrolli i sequence ACL](https://raw.githubusercontent.com/postgres/postgres/REL_18_STABLE/src/backend/commands/sequence.c).
Prova me rol pa sequence grants kryhet vetem ne kopje te izoluar pas miratimit;
nese deshton, ndalo dhe heto para se te zgjerosh privilegjet. Nese skema kalon
nga identity ne nje default nextval/serial, ky arsyetim duhet rishikuar.

```sql
BEGIN;
CREATE ROLE retail_admin_bootstrap
  NOLOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1;
REVOKE ALL PRIVILEGES ON DATABASE retail_management_db FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM retail_admin_bootstrap;
GRANT CONNECT ON DATABASE retail_management_db TO retail_admin_bootstrap;
GRANT USAGE ON SCHEMA public TO retail_admin_bootstrap;
GRANT SELECT ON TABLE public.users TO retail_admin_bootstrap;
GRANT INSERT (first_name,last_name,email,password_hash,role,is_active)
  ON TABLE public.users TO retail_admin_bootstrap;
ALTER ROLE retail_admin_bootstrap IN DATABASE retail_management_db
  SET search_path = pg_catalog, public;
ALTER ROLE retail_admin_bootstrap IN DATABASE retail_management_db
  SET statement_timeout = '10s';
COMMIT;
```

Pas `\password retail_admin_bootstrap`, propozo aktivizim te perkohshem vetem
kur operatori eshte gati. P.sh. psql mund te gjeneroje afatin pa password ne SQL:

```sql
SELECT format('ALTER ROLE retail_admin_bootstrap LOGIN VALID UNTIL %L',
              current_timestamp + interval '30 minutes') \gexec
```

Mos implemento ose nis bootstrap ne kete faze. Mjeti i ardhshem kerkon miratim,
input real te operatorit, getpass + konfirmim dhe Argon2id, lidhje te vecante
shkrimi te kufizuar dhe transaksion SERIALIZABLE. Ai kontrollon users bosh dhe
verifikon rezultatin para COMMIT. Nuk perdor lidhjen READ ONLY te API-se.

Mos i jep MAINTAIN/UPDATE/DELETE vetem per `LOCK TABLE`: lock-u i forte i
propozuar me pare nuk perputhet me privilegjet minimale SELECT/INSERT. Perdore
SERIALIZABLE me kontrollin e users bosh, trajto gabimet e serializimit si ndalim
dhe mos bej retry te verber. Kjo nuk e ben ACL-ne nje kufizim "vetem nje rekord":
roli INSERT-capable mund te krijoje disa users gjate dritares aktive. Kerkohen
mjet i kontrolluar, operator i vetem, monitorim dhe revokim i menjehershem.
Asnje lidhje automatike me customers dhe asnje password i paracaktuar.

## 6. Verifikimi i propozuar i privilegjeve — SELECT vetem

Komandat me emrat e roleve ekzekutohen vetem pasi rolet te ekzistojne. Sot emrat
nuk ekzistojne, ndaj keto query nuk jane ekzekutuar. Perserit kontrollet per te
dy rolet dhe krahaso me matricen e privilegjeve me siper.

```sql
SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,
       rolinherit,rolreplication,rolbypassrls
FROM pg_roles WHERE rolname IN ('retail_api_runtime','retail_admin_bootstrap');

SELECT has_database_privilege('retail_api_runtime','retail_management_db','CONNECT') AS connect_ok,
       has_database_privilege('retail_api_runtime','retail_management_db','CREATE') AS forbidden_create,
       has_database_privilege('retail_api_runtime','retail_management_db','TEMP') AS forbidden_temp,
       has_schema_privilege('retail_api_runtime','public','USAGE') AS usage_ok,
       has_schema_privilege('retail_api_runtime','public','CREATE') AS forbidden_schema_create;

SELECT t.relname,
       has_table_privilege('retail_api_runtime',t.oid,'SELECT') AS can_select,
       has_table_privilege('retail_api_runtime',t.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS forbidden_table_right,
       has_any_column_privilege('retail_api_runtime',t.oid,'INSERT,UPDATE,REFERENCES') AS forbidden_column_right
FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
WHERE n.nspname='public' AND t.relkind='r' ORDER BY t.relname;

SELECT t.relname,
       has_sequence_privilege('retail_api_runtime',t.oid,'USAGE,SELECT,UPDATE') AS forbidden_sequence_right
FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
WHERE n.nspname='public' AND t.relkind='S';

SELECT r.rolname FROM pg_roles r
WHERE r.rolname<>'retail_api_runtime'
  AND pg_has_role('retail_api_runtime',r.oid,'SET'); -- expected: zero rows

SELECT count(*) AS memberships FROM pg_auth_members
WHERE member=(SELECT oid FROM pg_roles WHERE rolname='retail_api_runtime');

SELECT t.relname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
WHERE n.nspname='public'
  AND t.relowner=(SELECT oid FROM pg_roles WHERE rolname='retail_api_runtime');

SELECT a.attname,
       has_column_privilege('retail_admin_bootstrap','public.users',a.attname,'INSERT') AS can_insert
FROM pg_attribute a WHERE a.attrelid='public.users'::regclass
  AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum;
```

Runtime can_select duhet te jete true vetem per 5 tabelat e lejuara; te gjitha
forbidden flags false. Bootstrap can_insert true vetem per 6 kolonat e listuara,
jo user_id/created_at; asnje UPDATE/DELETE/TRUNCATE/MAINTAIN. Te dy rolet duhet
te kene zero memberships, zero grant options dhe asnje objekt ne pronesi.
Kontrollo edhe ACL e databases/skemes, grantet ne kolona, default ACL,
SECURITY DEFINER functions, pg_parameter_acl dhe tablespaces. Mos nxirr
perfundimin nga nje REVOKE ose nga NOINHERIT pa matur privilegjet efektive.

## 7. Revokimi bootstrap pas perdorimit — vetem propozim

Operatori ndalon mjetin pasi te verifikohet COMMIT i miratuar. Fillimisht mbyll
lidhjet e tij; nese mbeten sesione te ketij roli, terminimi i tyre kerkon miratim
te shprehur dhe duhet kufizuar vetem tek ky rol, jo tek sesionet administrative.

```sql
BEGIN;
ALTER ROLE retail_admin_bootstrap NOLOGIN PASSWORD NULL;
REVOKE INSERT (first_name,last_name,email,password_hash,role,is_active)
  ON TABLE public.users FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM retail_admin_bootstrap;
REVOKE ALL PRIVILEGES ON DATABASE retail_management_db FROM retail_admin_bootstrap;
COMMIT;
```

NOLOGIN ndalon lidhje te reja, jo sesionet tashme aktive. PUBLIC CONNECT/USAGE
mund te mbetet efektiv pavaresisht REVOKE direkt; nuk pretendohet se roli eshte
pa asnje privilegj vetem nga keto komanda. Pas mbylljes se sesioneve provo
NOLOGIN, password NULL dhe mungesen e INSERT efektiv ne cdo kolone users.
Roli nuk fshihet; nuk perdoret DROP OWNED, nuk ndryshon pronesia dhe nuk hiqen
objekte te projektit. Grantet e mundshme te tjera/memberships kerkojne auditim.

## 8. Plani i testimit dhe kriteret e pranimit

**Tani:** vetem SELECT per inventar, ACL, fingerprint-e, integritet dhe kontroll
te backup-it ekzistues me --list. Nuk pretendohet se rolet e propozuara kalojne
teste reale para se te krijohen.

**Pas miratimit, ne databaze/cluster te izoluar me backup-in e RI:**

| Kontrolli | Rezultati i pritur |
| --- | --- |
| Runtime SELECT 5 tabela | sukses; pagination/search/auth user lookup pa grants shtese |
| SELECT payments/payment_documents | permission denied |
| INSERT users | permission denied, jo shtim test-user ne origjinale |
| UPDATE invoices ose products.current_price | permission denied |
| DELETE/TRUNCATE invoice_items | permission denied |
| CREATE permanent/temp table ose schema | permission denied |
| ALTER constraints / DROP objekte | permission denied, jo-pronar |
| GRANT/ALTER ROLE dhe SET ROLE administrativ/pronar | permission denied |
| nextval/setval ose sequence SELECT nga runtime | permission denied; prova vetem ne izolim |
| Bootstrap INSERT me 6 kolona, identity te lene default, pa sequence grant | sukses vetem ne kopjen testuese |
| Bootstrap explicit user_id ose UPDATE/DELETE | permission denied |
| Backend me role runtime | kalon privilege gate; auth end-to-end me fixture vetem ne izolim |
| Backend me admin/bootstrap/writer | 503 i sanitizuar |
| Revokimi bootstrap | NOLOGIN; zero INSERT efektiv; asnje sesion i hapur bootstrap |

Ne provat e lejeve caktivizo READ ONLY **vetem ne izolim**, qe deshtimi te vije
nga ACL (zakonisht SQLSTATE 42501), jo vetem nga setting-u i sesionit (25006).
Edhe ROLLBACK nuk anulon nextval; prandaj nuk perdoret kjo metode mbi origjinalen.
Rolet jane cluster-wide: izolimi ideal eshte instance/cluster me vete; nese
perdoret vetem nje DB e re ne te njejtin cluster, ndalohen ndryshimet e roleve
reale dhe duhen emra testimi/plan i miratuar qe nuk prekin konfigurimin live.

Ne origjinale perdor vetem has_*_privilege/catalog SELECT dhe fingerprint-e.
Mat para/pas tabelat, rows, PK/FK/UNIQUE/CHECK, indekset, sequences dhe ACL-te.
Pas ekzekutimit te miratuar vetem ndryshimet e deklaruara te roleve/ACL-ve duhet
te ndryshojne; permbajtja e 7 tabelave, skriptet dhe statuset PENDING mbeten
identike. Ndalim ne cdo mospërputhje; mos bej zgjerim privilegjesh automatik.

## 9. Rendi i miratimeve

1. Backup i ri i gjendjes pas importimit, manifest dhe test rikthimi i izoluar.
2. Analiza e ndikimit dhe miratimi i PUBLIC TEMP; asnje ndryshim ne DB te tjera.
3. Miratimi i roleve runtime/bootstrap, emrave, kufijve dhe grant-eve te sakta.
4. Miratimi i izolimit HBA/listen dhe cdo reload/restart, vec nga grantet SQL.
5. Pas kalimit te testeve te izolimit, aktivizimi runtime dhe konfigurimi lokal
   i kredencialeve pa shfaqje sekretesh.
6. Miratim i vecante per implementim/ekzekutim bootstrap, te dhenat reale te
   operatorit dhe revokimin pas perdorimit. Nuk krijohet ende super_admin.

**DATA IMPORT INCOMPLETE: 49 invoices and 3,471 source rows require review.**
Asnje status PENDING nuk ndryshohet nga ky plan. Asnje hap nuk eshte ekzekutuar.

## 10. Neon bootstrap addendum (Phase 3 Step 5A)

This addendum documents a separate implementation; it does not authorize live
role/grant/credential/account changes. The historical local procedure above is
not a Neon execution procedure and the local bootstrap remains unchanged.

See [Neon administrator provisioning](../docs/NEON_ADMIN_PROVISIONING.md) for the
complete target pins, profile contract, operator workflow and retirement gates.
The new tool is `backend/bootstrap_neon_admin.py`; offline tests are
`backend/test_neon_bootstrap.py`. Neither creates roles, grants or credential files.

The proposed temporary role is `retail_neon_admin_bootstrap`, never the runtime
login. Allow only CONNECT on neondb, USAGE on public, table SELECT on users and
INSERT on first_name,last_name,email,password_hash,role,is_active. No elevated
attributes, other-role memberships, ownership, grant options, sequence privileges,
CREATE/TEMP or unrelated relation privileges are allowed. Explicitly approve the
automatic incoming creator membership from neondb_owner with ADMIN=true,
INHERIT=false, SET=false. Do not alter other memberships or shared grants.

Provision initially NOLOGIN; separately activate LOGIN for at most 30 minutes,
with connection limit 1 and a strong random database credential in a dedicated
CurrentUser-DPAPI/NTFS-restricted artifact outside Git. The tool verifies the pinned
direct endpoint, neondb, verify-full CA, current/session identity, effective
privileges, reviewed users schema and empty table before its single bound INSERT.
It rechecks in a bounded SERIALIZABLE transaction and verifies the stored Argon2id
super_admin row before explicit commit. No retry, upsert or automatic deletion.

Before-commit errors roll back the row; identity allocation may survive rollback.
Never reset sequences automatically. An uncertain commit requires read-only
reconciliation. Privileges alone do not enforce exactly one row: retain single
operator control and retire promptly after either success or failure. Disable
LOGIN, close/appropriately terminate only bootstrap sessions, clear its password,
revoke its narrow grants and preferably drop the unowned role. Verify retirement
before removing its dedicated artifact. Preserve the application account, runtime
role/profile, verification credentials, CA, local database and .env.

Offline mocks are not proof of PostgreSQL catalog SQL, identity ACL behavior or
live bootstrap success. Disposable-lab validation and all live provisioning and
retirement operations require separate approval. No schema or API changes are
needed for existing Argon2id login using the SELECT-only runtime role.
