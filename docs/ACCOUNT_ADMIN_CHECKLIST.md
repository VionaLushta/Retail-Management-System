# Lista për administruesen dhe prova reale e llogarive

Ky dokument përgatit veprimet; nuk ekzekuton asgjë. Lidhja reale Neon dhe
migrimet e mëposhtme ende nuk janë verifikuar në databazën e përbashkët.

## 1. Përgatitja dhe rendi i ekzekutimit

1. Zgjidhni timeout-in e endpoint-it ekzistues dhe konfirmoni projektin,
   branch-in dhe databazën `neondb`. Mos krijoni branch/databazë të re për këtë
   aktivizim dhe mos ndryshoni endpoint-in ose CA-në e miratuar.
2. Planifikoni një ndalim të shkurtër të backend-it dhe backup/recovery sipas
   procedurës suaj. Migrimi shton një kolonë që kërkohet nga login-i dhe `/me`.
3. Me operatorin e autorizuar të migrimeve ekzekutoni, **vetëm një herë**:
   `database/migrations/001_account_security.sql`.
   Shton `users.credential_version` dhe tabelën/index-in e reset tokens.
   Ka transaksion të vetin; nëse dështon, mos vazhdoni me grants dhe mos
   fshini kolonë/tabelë ekzistuese për ta detyruar. Nuk është migrim idempotent.
4. Krijoni/review-oni rolin `retail_account_writer` si më poshtë dhe caktoni
   password-in privatisht. Mos ndryshoni `retail_api_readonly`.
5. Pas krijimit të rolit, shqyrtoni dhe ekzekutoni:
   `database/migrations/001_account_writer_grants.sql`.
   Ky është hap i veçantë grants, pas migrimit të skemës dhe krijimit të rolit.
6. Kryeni kontrollet më poshtë. Pastaj vendosni konfigurimin lokal dhe nisni
   backend-in. Asnjëri fajll SQL nuk ekzekutohet nga aplikacioni automatikisht.

Mos përdorni rolin readonly ose account writer për migrimin/provisioning.
Mos ekzekutoni `database/schema.sql` mbi databazën ekzistuese: është dump-i
historik i skemës, jo migrimi i këtij funksioni.

## 2. Krijimi dhe privilegjet minimale të rolit

Fillimisht kontrolloni vetëm atributet, pa password/hash:

```sql
SELECT rolname, rolcanlogin, rolsuper, rolinherit, rolcreaterole,
       rolcreatedb, rolreplication, rolbypassrls
FROM pg_roles WHERE rolname = 'retail_account_writer';
```

Nëse roli **nuk ekziston**, operatori i autorizuar mund të ekzekutojë:

```sql
CREATE ROLE retail_account_writer
  LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION NOBYPASSRLS;
```

Nëse ekziston, kontrolloni përdorimin dhe grants e tij; mos e rikrijoni ose
resetoni password-in pa koordinim. Roli nuk duhet të jetë anëtar i roleve të tjera.

Në një sesion **psql** të operatorit, caktoni password-in me prompt të fshehur:

```text
\password retail_account_writer
```

Kjo është metakomandë psql, jo SQL për Neon SQL Editor. Mos vendosni password në
`CREATE ROLE ... PASSWORD '...'`, në fajlla SQL, command line, screenshots ose chat.
Nëse operatori përdor mekanizëm tjetër të sigurt për password-in, ruajeni vetëm
në menaxherin e sekreteve dhe konfigurimin lokal përkatës.

Fajlli i grants jep saktësisht:

| Objekt | Privilegje |
| --- | --- |
| Databaza `neondb` | CONNECT |
| Skema `public` | USAGE |
| `users` | SELECT; INSERT(first_name,last_name,email,password_hash,role,is_active); UPDATE(password_hash,credential_version) |
| `users_user_id_seq` | USAGE |
| `password_reset_tokens` | SELECT; INSERT(token_hash,user_id,credential_version,created_at,expires_at,consumed_at); UPDATE(consumed_at) |

Nuk jepen DELETE, TRUNCATE, ndryshim rolesh/aktivizimi, ose shkrime në tabelat
e produkteve, klientëve, faturave dhe pagesave.

**PUBLIC/inheritance:** NOINHERIT nuk heq privilegjet e PUBLIC. Kontrolli i
aplikacionit refuzon CREATE/TEMP në databazë, CREATE në çdo skemë, memberships,
qasje SET/USAGE në role të tjera dhe shkrime jashtë dy tabelave. Nëse këto vijnë
nga PUBLIC, `REVOKE ... FROM retail_account_writer` nuk i mohon ato. Administruesja
duhet të planifikojë veçmas kufizimin e grants të PUBLIC dhe ruajtjen e qasjes
së roleve të tjera të nevojshme. Mos bëni revoke global pa review të ndikimit.
Mos dobësoni `verify_writer` për të kaluar këtë kontroll.

## 3. Verifikimi i skemës pa të dhëna personale

Këto SELECT nuk lexojnë password, token, email ose të dhëna llogarish:

```sql
SELECT current_database() = 'neondb' AS correct_database;

SELECT EXISTS (
  SELECT 1 FROM information_schema.columns
  WHERE table_schema='public' AND table_name='users'
    AND column_name='credential_version' AND data_type='bigint'
    AND is_nullable='NO' AND column_default IS NOT NULL
) AS credential_version_present;

SELECT to_regclass('public.password_reset_tokens') IS NOT NULL AS reset_table_present,
       to_regclass('public.password_reset_tokens_user_idx') IS NOT NULL AS reset_index_present;

SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='public' AND table_name='password_reset_tokens'
ORDER BY ordinal_position;

SELECT conname, contype, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid=to_regclass('public.password_reset_tokens');
```

Tre kontrollet e para duhet të dalin true. Kolonat e reset-it duhet të jenë
`token_hash`, `user_id`, `credential_version`, `created_at`, `expires_at`,
`consumed_at`; nuk ka kolonë token-i plaintext. Kontrolloni PK mbi token_hash,
FK te users me ON DELETE CASCADE, hash-in 64-heksadecimal, versionin jo negativ
dhe expires_at > created_at.

Për rolin readonly, të dyja vlerat e mëposhtme duhet të dalin false:

```sql
SELECT has_table_privilege('retail_api_readonly','public.password_reset_tokens',
         'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') AS unexpected_table_access,
       has_any_column_privilege('retail_api_readonly','public.password_reset_tokens',
         'SELECT,INSERT,UPDATE,REFERENCES') AS unexpected_column_access;
```

Për writer-in, pas grants, këto duhet të jenë false:

```sql
SELECT has_database_privilege('retail_account_writer','neondb','CREATE') AS database_create,
       has_database_privilege('retail_account_writer','neondb','TEMP') AS database_temp,
       EXISTS(SELECT 1 FROM pg_namespace
              WHERE has_schema_privilege('retail_account_writer',oid,'CREATE')) AS schema_create,
       EXISTS(SELECT 1 FROM pg_auth_members
              WHERE member=(SELECT oid FROM pg_roles WHERE rolname='retail_account_writer')) AS memberships;
```

Këto SELECT paraprake nuk zëvendësojnë kontrollin e plotë `verify_writer` që
verifikon TLS, identitetin dhe grants efektive për çdo kolonë gjatë lidhjes.

## 4. Host, database, username dhe password i writer-it

| Fusha e lidhjes | Burimi real në kod |
| --- | --- |
| host | `%APPDATA%\postgresql\retail-api-runtime\runtime.json`, environment.NEON_PGHOST; endpoint pin verifikohet |
| port | I njëjti profil, NEON_PGPORT; duhet 5432 |
| database | I njëjti profil, NEON_PGDATABASE; duhet neondb |
| username | Fiks në `backend/account_database.py`: `retail_account_writer` |
| password | Vetëm `ACCOUNT_DB_PASSWORD` nga `backend/.env` |
| TLS/CA | I njëjti profil: verify-full dhe CA e miratuar, me hash të verifikuar |

`account_connection()` merr një kopje të konfigurimit të profilit, pastaj
zëvendëson vetëm user/password me ato të writer-it. Nuk ndryshon profilin në disk.
`NEON_API_PGUSER` i profilit duhet të mbetet `retail_api_readonly`.
Nuk ekzistojnë variabla funksionale `ACCOUNT_DB_HOST`, `ACCOUNT_DB_USER` ose
`ACCOUNT_DB_NAME`; mos i shtoni duke pritur që kodi t'i lexojë.

Vetëm pasi migrimi dhe grants të jenë gati, shtoni manualisht në `backend/.env`,
pa zëvendësuar rreshtat ekzistues SMTP:

```dotenv
ACCOUNT_WRITES_ENABLED=true
ACCOUNT_DB_PASSWORD=VENDOS_PASSWORDIN_E_WRITER_KETU
FRONTEND_URL=http://127.0.0.1:5173
```

Mos përdorni password-in e operatorit, readonly, Gmail-it ose përdoruesit të
aplikacionit. Sekretin vendoseni vetëm lokalisht; `.env` injorohet nga Git.

## 5. Prova e lidhjes writer pa shkrime

Nga rrënja e projektit, në PowerShell, pas konfigurimit dhe autorizimit të lidhjes:

```powershell
@'
from backend.account_database import account_connection
try:
    with account_connection() as db:
        row = db.execute("SELECT current_database()='neondb' AND current_user='retail_account_writer' AND session_user='retail_account_writer' AS valid").fetchone()
        print('ACCOUNT_WRITER_PREFLIGHT_OK' if row['valid'] else 'ACCOUNT_WRITER_IDENTITY_REJECTED')
except Exception as exc:
    print('ACCOUNT_WRITER_PREFLIGHT_FAILED error_type=' + type(exc).__name__)
'@ | .\.venv\Scripts\python.exe -B -
```

Kjo hap lidhje dhe kontrollon grants efektive me SELECT; nuk regjistron përdorues,
nuk ndryshon password dhe nuk dërgon email. Nuk printon kwargs, profilin ose
mesazhin e papërpunuar të exception-it. `ConnectionTimeout` do të thotë se lidhja
ende nuk përfundon; nuk provon password ose grants të saktë/pasaktë.

Pastaj nisni backend-in me profilin readonly ekzistues:

```powershell
.\.venv\Scripts\python.exe -B -m backend.neon_local
```

Prisni `Application startup complete` dhe `Uvicorn running`. Kjo verifikon
preflight-in readonly të nisjes, jo writer-in; prova writer më sipër është më vete.
Nëse porti 8000 është i zënë, ndalni vetëm backend-in e identifikuar të projektit.

## 6. Prova reale nga Chrome

Në terminal të dytë:

```powershell
cd frontend
npm.cmd run dev
```

Hapni `http://127.0.0.1:5173` në Chrome dhe përdorni modalitetin real, jo Demo.
Mos ndani screenshots/payloads me password ose link reset-i. Network panel
mund të shfaqë këto të dhëna në request body; kontrolloni vetëm statuset.

1. **Regjistrim:** hapni `/register`, emër, mbiemër, email që e kontrolloni dhe
   password të ri 12–128 karaktere (maksimumi 512 UTF-8 bytes). Prisni POST
   `/api/auth/register` = 201 dhe kalim te login. Kontrolloni emailin e mirëseardhjes.
   Nëse adresa është tashmë e regjistruar, mos fshini/ndryshoni llogarinë:
   përdorni llogarinë ekzistuese ose një alias të ri që e merrni në inbox-in tuaj.
   Regjistrimi nuk ju kyç automatikisht dhe krijon vetëm rolin customer.
2. **Login:** kyçuni një herë me kredencialet e reja. Prisni POST
   `/api/auth/login` = 200 dhe një email login-i. Në backend prisni
   `login_task_scheduled`, `task_started`, `smtp_started`, `smtp_accepted`.
   Rifreskoni faqen (`/me`): nuk duhet email tjetër. Dilni dhe provoni password
   të gabuar: 401, pa email. Kyçuni saktë përsëri: një njoftim i ri pritet.
3. **Ndryshim password-i:** te My account hapni Change password (ose
   `/change-password`). Provoni fillimisht current password të gabuar: 400, pa
   ndryshim/email. Pastaj current password të saktë dhe një të ri, të konfirmuar:
   200, njoftim ndryshimi dhe dalje nga sesioni. Sesionet e vjetra duhet të marrin
   401 në kërkesën pasuese. Password-i i vjetër nuk duhet të punojë; i riu po.
4. **Forgot:** dilni, hapni `/forgot-password`, shkruani emailin tuaj dhe kërkoni
   linkun. Prisni 202 dhe mesazhin e përgjithshëm. Një adresë që nuk ekziston
   duhet të marrë të njëjtin mesazh publik, por jo email. Kjo nuk garanton dërgim.
5. **Reset:** hapni linkun nga emaili brenda 15 minutash. Ai përdor
   `/reset-password#token=...`; fragmenti hiqet nga URL pasi lexohet. Vendosni
   password tjetër dhe konfirmimin: 200, email konfirmimi dhe login përsëri.
   Rihapni **linkun origjinal nga emaili**, jo URL-në e pastruar, dhe tentoni ta
   përdorni sërish: duhet 400 pa ndryshim/email të ri. Sesionet e mëparshme duhet
   të jenë të pavlefshme.
6. **Skadim:** kërkoni një link të ri për llogarinë tuaj, mos e përdorni për më
   shumë se 15 minuta dhe pastaj provoni reset: duhet 400. Nuk nevojitet ndryshim
   manual i timestamps në databazën e përbashkët. Kërkesa për link tjetër e
   pavlefshmëron linkun e mëparshëm gjithashtu.

`smtp_accepted` provon pranim nga Gmail, jo inbox të garantuar. Kontrolloni edhe
spam-in dhe fazën e gabimit në log nëse mungon emaili. Mos bëni shumë tentativa
njëra pas tjetrës: limitet e llogarisë janë 5/15 minuta për secilin operacion;
login-i ka limitin ekzistues 5/5 minuta. Për 429 prisni sipas Retry-After.

Integrimi real quhet i verifikuar vetëm pasi këto prova të përfundojnë realisht.
