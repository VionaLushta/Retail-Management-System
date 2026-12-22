# Dërgesat në Retail Studio

## Para aktivizimit

Apliko si pronar të databazës migrimin `database/migrations/011_carrier_dispatch.sql` pas 010 para se të nisësh versionin e ri. Pa 011 historiku i porosive mbetet i lexueshëm, ndërsa porositë e reja me korrier dhe nisja përmes DHL kthejnë gabimin 503 kur kërkojnë kolonat e reja. Migrimi ruan historikun pa ia atribuar një kompanie reale porositë e vjetra. Për kthim mbrapa ndal worker-in dhe rakordo dërgesat aktive me DHL para çdo ndryshimi të skemës.

Checkout-i regjistron preferencën e klientit. Konfirmo mbulimin dhe tarifat para pranimit. Për kompanitë pa lidhje API, stafi e regjistron dërgesën jashtë aplikacionit dhe ndryshon statusin te Orders. Emailat e statusit përdorin SMTP ekzistues.

## Qasja zyrtare

- [MyDHL API](https://developer.dhl.com/api-reference/dhl-express-mydhl-api) kërkon llogari aktive biznesi DHL Express. Zgjidh Get Access, regjistro aplikacionin dhe kërko nga përfaqësuesi kredencialet Basic Auth për test dhe prodhim. Numri i llogarisë së transportit është i veçantë. [Referenca e DHL](https://developer.dhl.com/sites/default/files/2026-11/MyDHL%20API%20Reference%20data%20guide%20%283.4.1%29_0.pdf) përdor KV për Kosovën. Kërko verifikim për origjinën, destinacionin, kodin e produktit dhe arkëtimin cash ose me kartë në dorëzim. Përdor Rating për të kontrolluar produktet e llogarisë. Mbulimi ndërkombëtar nuk garanton shërbim vendor.
- [Express Postë e Shpejtë / EDS-KS](https://eds-ks.com/sq/) publikon integrim API për krijim dhe përditësim. Kërko qasje biznesi te info@eds-ks.com ose 049 553 101.
- [Posta e Kosovës](https://postakosoves.com/kontakti/) në +383 45 851 001. [Raporti 2025](https://postakosoves.com/wp-content/uploads/2026/04/Raporti-Vjetor-2025.pdf) përmend API për gjurmim dhe përpunim, kryesisht për dërgesa hyrëse. Kërko qasje për tregtarë për dërgesat dalëse.
- [Albanian Courier Kosovë](https://www.albaniancourier.al/ks/?page_id=135) në 049 161 313. [Faqja për Shqipërinë](https://al.albaniancourier.al/) përmend integrime e-commerce. Kërko konfirmim të veçantë për Kosovën.

Për secilën kompani kërko specifikimin OpenAPI ose udhëzuesin teknik, autentikimin, adresën e testimit, tarifat, arkëtimin, etiketën, identifikuesin unik, kontrollin e dublikatave, anulimin, kodet e gjurmimit, kufijtë e kërkesave dhe nënshkrimin e webhook-ut nëse ofrohet. Mos vendos çelësa në frontend, dokumentacion apo Git.

## Testimi i DHL

Në backend/.env përdor vetëm kredencialet e mjedisit të zgjedhur. Në mungesë të DHL_MODE integrimi është i fikur.

Kontrolli lokal `.venv\Scripts\python.exe -m backend.shipping_worker --check` liston fushat që mungojnë ose janë të pavlefshme për cash dhe kartë. Nuk shfaq të dhënat, nuk bën lidhje me rrjetin dhe nuk verifikon vlefshmërinë e kredencialeve te DHL.

```dotenv
DHL_MODE=test
DHL_KEY=
DHL_SECRET=
DHL_ACCOUNT=
DHL_PRODUCT=
DHL_SHIPPER_JSON=
DHL_CASH_SERVICES=
DHL_CARD_SERVICES=
```

Për test pa rrjet ekzekuto `.venv\Scripts\python.exe -m unittest backend.test_shipping`. Me çelësat testues, ruaj kërkesën e miratuar nga DHL me të dhëna testuese në local-artifacts/dhl-test.json. Nga rrënja ekzekuto `.venv\Scripts\python.exe -m backend.shipping_worker --sandbox local-artifacts/dhl-test.json`. Kjo dërgon vetëm dokumentin JSON te POST https://express.api.dhl.com/mydhlapi/test/shipments. Nuk lexon porosi, nuk ruan ID dhe nuk dërgon email. Testo veçmas përgjigjet e gjurmimit me DHL para prodhimit. Mos përdor të dhëna klientësh në test.

## Prodhimi krijon dërgesa me pagesë

Aktivizo vetëm pas validimit me DHL të formatit, etiketës, kodeve PU dhe OK, produktit vendor, pagesës dhe limiteve të gjurmimit. Ky konfigurim mbulon një pako brenda Kosovës pa doganë. Dorëzimi i pakos te DHL organizohet veçmas. Nuk rezervon marrje nga korrieri dhe nuk konfirmon pagesën e klientit.

1. Konfiguro SMTP dhe profilin ekzistues të shkrimit Neon. Vendos kredencialet e prodhimit, DHL_MODE=production, DHL_ACCOUNT dhe DHL_PRODUCT. DHL_SHIPPER_JSON është objekti JSON shipperDetails në një rresht me postalAddress (countryCode KV, postalCode, cityName, addressLine1) dhe contactInformation (companyName, fullName, phone, email).
2. Për secilën mënyrë pagese vendos listën JSON valueAddedServices sipas kontratës. Vlera tekstuale $TOTAL në një fushë të shërbimit zëvendësohet me totalin e porosisë. Lëre bosh për të bllokuar metodën pa marrëveshje. Lista [] nuk kërkon arkëtim nga DHL dhe duhet përdorur vetëm nëse pagesa është rregulluar veçmas.
3. Nis veçmas `.venv\Scripts\python.exe -m backend.shipping_worker --production` në të njëjtin profil lokal. Mbaje aktiv dhe monitoro daljen. Nisja e zakonshme e aplikacionit nuk nis worker-in.
4. Si Super Admin hap Orders, kalo porosinë DHL në Processing dhe hap View order. Fut peshën reale në kg, përmasat në cm, përmbajtjen dhe orën e ardhshme lokale me kohë të mjaftueshme për ciklin pesëminutësh. Konfirmimi i butonit Create real DHL shipment e vendos porosinë në radhë. Mos përdor ndryshimin manual në Shipped nëse do integrim.
5. Worker-i thërret POST /shipments, ruan vetëm numrin e kthyer nga DHL dhe shkruan etiketat PDF në local-artifacts/dhl kur kthehen. Mbroji këto skedarë sepse përmbajnë të dhëna personale. GET /shipments/{shipmentTrackingNumber}/tracking lexohet çdo pesë minuta. PU kalon në Shipped, OK në Delivered. Nëse vjen së pari OK dërgohet vetëm emaili i dorëzimit. Statuset e tjera nuk ndryshojnë porosinë. Rifresko View order për gjendjen aktuale.
6. Nëse dërgimi ngec në sending, kontrollo referencën WEB-{order_id} me DHL para çdo riprovimi. Operatori i databazës duhet të rakordojë numrin autentik dhe fazën tracking ose të kthejë fazën queued vetëm pasi DHL konfirmon se nuk ekziston dërgesë. Në emailing kontrollo SMTP para rikthimit në notify. Dështimet e zakonshme SMTP riprovohen. Anulimet pas nisjes dhe kthimet trajtohen me DHL jashtë aplikacionit.
