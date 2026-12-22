# Checkpoint i raportimit financiar

Raporti shfaq veçmas numrin dhe vlerën e porosive të anuluara. Totali i porosive
të regjistruara dhe renditja e produkteve përfshijnë të gjitha statuset.
Para grantit, API-ja kthen `null` për të dyja metrikat e anulimeve dhe ndërfaqja
i shfaq si të padisponueshme.

## Hapat e mbetur

1. Merr miratim për aplikimin e `database/migrations/010_report_order_status.sql`
   vetëm në degën e izoluar `codex-write-test`. Verifiko identitetin e degës para
   ekzekutimit dhe përdor rolin pronar. Migrimi jep vetëm `SELECT` për kolonën
   `customer_orders.status` te `retail_api_readonly`.
2. Verifiko që roli i leximit ka grantin e kolonës `status` dhe që kontrolli i
   privilegjeve ende refuzon kolonat e kontaktit dhe çdo privilegj shkrimi.
3. Përsërit testimin në Edge → API → Neon me të dhëna sintetike. Krahaso numrin dhe
   vlerën e anulimeve me një agregim të pavarur, provo një periudhë bosh, filtrat
   UTC dhe aksesin sipas roleve.

Testet e frontend-it dhe backend-it, build-i dhe prova në Edge përpara grantit
kanë kaluar. Agregimi me leje leximi të statusit është verifikuar në Neon në një
transaksion vetëm për lexim. Prova me grantin e ri te roli normal i aplikacionit
mbetet e hapur. Migrimi 010 nuk është ekzekutuar.
