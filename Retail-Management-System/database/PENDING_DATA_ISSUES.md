# Faturat dhe te dhenat ne pritje te shqyrtimit

> **DATA IMPORT INCOMPLETE: 49 invoices and 3,471 source rows require review.**

Burimi: `full_import_plan_report.json`. Ky dokument regjistron ceshtjet e hapura dhe vendimet e miratuara; nuk autorizon ose kryen importim. Importimi provues i 5 faturave mbetet i pandryshuar.

## Permbledhje

| Problemi | Fatura | Rreshta te faturave te plota |
| --- | ---: | ---: |
| Cmime negative | 2 | 2 |
| Saktesi cmimi e pambeshtetur | 4 | 122 |
| Data/orare kontradiktore | 43 | 3 347 |
| **Gjithsej** | **49** | **3 471** |

Nuk ka mbivendosje mes kategorive. Numri i rreshtave ne liste perfshin te gjithe rreshtat e seciles fature qe mbahet jashte importimit, jo vetem qelizat problematike. Vetem 2 rreshta kane cmim negativ dhe 4 rreshta kane cmim me saktesi te pambeshtetur. Asnje rresht identik nuk duhet hequr.

## Regjistri i plote

`PENDING` do te thote se fatura e plote mbetet jashte importimit deri ne nje vendim te dokumentuar. Kodet Z1-Z3 shpjegohen me poshte.

| Fatura | Arsyeja e bllokimit | Rreshta te prekur | Statusi | Mundesite |
| --- | --- | ---: | --- | --- |
| `536591` | Disa kohe burimore: 2010-12-01 16:57:00; 2010-12-01 16:58:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 40 | PENDING | Z3 |
| `540185` | Disa kohe burimore: 2011-01-05 13:40:00; 2011-01-05 13:41:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 29 | PENDING | Z3 |
| `541596` | Disa kohe burimore: 2011-01-19 16:18:00; 2011-01-19 16:19:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 103 | PENDING | Z3 |
| `541631` | Disa kohe burimore: 2011-01-20 10:47:00; 2011-01-20 10:48:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 72 | PENDING | Z3 |
| `541809` | Disa kohe burimore: 2011-01-21 14:58:00; 2011-01-21 14:59:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 91 | PENDING | Z3 |
| `541816` | Disa kohe burimore: 2011-01-21 15:56:00; 2011-01-21 15:57:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 73 | PENDING | Z3 |
| `541849` | Disa kohe burimore: 2011-01-23 13:33:00; 2011-01-23 13:34:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 49 | PENDING | Z3 |
| `542217` | Disa kohe burimore: 2011-01-26 12:35:00; 2011-01-26 12:36:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 18 | PENDING | Z3 |
| `542806` | Disa kohe burimore: 2011-02-01 11:19:00; 2011-02-01 11:20:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 39 | PENDING | Z3 |
| `543171` | Disa kohe burimore: 2011-02-04 09:10:00; 2011-02-04 09:11:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 61 | PENDING | Z3 |
| `543179` | Disa kohe burimore: 2011-02-04 10:31:00; 2011-02-04 10:32:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 37 | PENDING | Z3 |
| `543182` | Disa kohe burimore: 2011-02-04 10:39:00; 2011-02-04 10:40:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 144 | PENDING | Z3 |
| `543777` | Disa kohe burimore: 2011-02-11 16:19:00; 2011-02-11 16:20:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 43 | PENDING | Z3 |
| `544186` | Disa kohe burimore: 2011-02-16 15:55:00; 2011-02-16 15:56:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 184 | PENDING | Z3 |
| `544667` | Disa kohe burimore: 2011-02-22 15:09:00; 2011-02-22 15:10:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 34 | PENDING | Z3 |
| `544926` | Disa kohe burimore: 2011-02-24 17:50:00; 2011-02-24 17:51:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 6 | PENDING | Z3 |
| `545460` | Disa kohe burimore: 2011-03-02 17:32:00; 2011-03-02 17:33:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 80 | PENDING | Z3 |
| `545713` | Disa kohe burimore: 2011-03-07 10:11:00; 2011-03-07 10:12:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 120 | PENDING | Z3 |
| `546388` | Disa kohe burimore: 2011-03-11 13:42:00; 2011-03-11 13:43:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 90 | PENDING | Z3 |
| `546986` | Disa kohe burimore: 2011-03-18 12:55:00; 2011-03-18 12:56:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 46 | PENDING | Z3 |
| `547690` | Disa kohe burimore: 2011-03-24 14:55:00; 2011-03-24 14:56:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 23 | PENDING | Z3 |
| `548203` | Disa kohe burimore: 2011-03-29 16:40:00; 2011-03-29 16:41:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 139 | PENDING | Z3 |
| `549245` | Disa kohe burimore: 2011-04-07 11:59:00; 2011-04-07 12:00:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 34 | PENDING | Z3 |
| `549524` | Disa kohe burimore: 2011-04-08 15:41:00; 2011-04-08 15:42:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 173 | PENDING | Z3 |
| `550193` | Cmimi 0.001 nuk ruhet saktesisht ne NUMERIC(12,2); nuk lejohet rrumbullakim automatik. | 93 | PENDING | Z2 |
| `550320` | Disa kohe burimore: 2011-04-17 12:37:00; 2011-04-17 12:38:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 89 | PENDING | Z3 |
| `550333` | Disa kohe burimore: 2011-04-17 14:05:00; 2011-04-17 14:06:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 22 | PENDING | Z3 |
| `550641` | Disa kohe burimore: 2011-04-19 15:53:00; 2011-04-19 15:54:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 9 | PENDING | Z3 |
| `550645` | Disa kohe burimore: 2011-04-19 16:30:00; 2011-04-19 16:31:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 7 | PENDING | Z3 |
| `552000` | Disa kohe burimore: 2011-05-05 15:55:00; 2011-05-05 15:56:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 143 | PENDING | Z3 |
| `553199` | Disa kohe burimore: 2011-05-15 15:13:00; 2011-05-15 15:14:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 59 | PENDING | Z3 |
| `553375` | Disa kohe burimore: 2011-05-16 14:52:00; 2011-05-16 14:53:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 39 | PENDING | Z3 |
| `553556` | Disa kohe burimore: 2011-05-17 16:48:00; 2011-05-17 16:49:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 51 | PENDING | Z3 |
| `554116` | Disa kohe burimore: 2011-05-22 15:11:00; 2011-05-22 15:12:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 13 | PENDING | Z3 |
| `558086` | Disa kohe burimore: 2011-06-26 11:58:00; 2011-06-26 11:59:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 49 | PENDING | Z3 |
| `561226` | Cmimi 0.001 nuk ruhet saktesisht ne NUMERIC(12,2); nuk lejohet rrumbullakim automatik. | 12 | PENDING | Z2 |
| `561369` | Disa kohe burimore: 2011-07-26 16:21:00; 2011-07-26 16:22:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 161 | PENDING | Z3 |
| `562128` | Disa kohe burimore: 2011-08-03 09:06:00; 2011-08-03 09:07:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 25 | PENDING | Z3 |
| `563245` | Disa kohe burimore: 2011-08-15 10:53:00; 2011-08-15 10:54:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 25 | PENDING | Z3 |
| `567183` | Disa kohe burimore: 2011-09-18 15:32:00; 2011-09-18 15:33:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 399 | PENDING | Z3 |
| `568200` | Cmimi 0.001 nuk ruhet saktesisht ne NUMERIC(12,2); nuk lejohet rrumbullakim automatik. | 15 | PENDING | Z2 |
| `568375` | Cmimi 0.001 nuk ruhet saktesisht ne NUMERIC(12,2); nuk lejohet rrumbullakim automatik. | 2 | PENDING | Z2 |
| `571735` | Disa kohe burimore: 2011-10-19 10:03:00; 2011-10-19 10:04:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 14 | PENDING | Z3 |
| `574076` | Disa kohe burimore: 2011-11-02 15:37:00; 2011-11-02 15:38:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 416 | PENDING | Z3 |
| `576057` | Disa kohe burimore: 2011-11-13 15:05:00; 2011-11-13 15:06:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 43 | PENDING | Z3 |
| `578548` | Disa kohe burimore: 2011-11-24 15:02:00; 2011-11-24 15:03:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 52 | PENDING | Z3 |
| `A563186` | Cmimi -11062.06 shkel CHECK (unit_price >= 0). | 1 | PENDING | Z1 |
| `A563187` | Cmimi -11062.06 shkel CHECK (unit_price >= 0). | 1 | PENDING | Z1 |
| `C545569` | Disa kohe burimore: 2011-03-03 16:25:00; 2011-03-03 16:26:00. invoices.invoice_date mban vetem nje vlere; zgjedhja kerkon vendim. | 3 | PENDING | Z3 |

## Zgjidhje te mundshme pa ndryshuar burimin

- **Z1 - Cmimet negative:** mbaje fatur?n te perjashtuar dhe ruaj vleren e sakte ne arkivin origjinal dhe raport. Kerko sqarim te kuptimit te transaksionit. Ne skemen aktuale nuk ka ruajtje besnike te ketij cmimi; mos e kthe ne vlere absolute, zero ose sasi negative per ta anashkaluar CHECK. Cdo perfaqesim alternativ kerkon miratim te vecante dhe dokumentim.
- **Z2 - Saktesia e cmimit:** mbaje faturen te perjashtuar dhe cmimin origjinal te pandryshuar. NUMERIC(12,2) nuk perfaqeson 0.001 saktesisht. Mos rrumbullakos dhe mos ndrysho sasine ose njesine per ta pershtatur. Ruajtja besnike ne databaze do te kerkonte ndryshim skeme te miratuar vecmas; ky dokument nuk e autorizon.
- **Z3 - Kohet kontradiktore:** ruaj te gjitha kohet dhe rreshtat origjinale ne burim/raport dhe mbaje faturen te perjashtuar. Shqyrto nese diferenca vjen nga regjistrimi gradual i se njejtes fature. Mund te propozohet nje rregull i dokumentuar per daten e kreut, p.sh. koha me e hershme, vetem pas miratimit; kjo nuk ruan te gjitha kohet e rreshtave ne skemen aktuale. Mos ndaj faturat duke shpikur numra faturash dhe mos zgjidh kohen automatikisht.

Per te gjitha rastet, perjashtimi i perkohshem ruan burimin dhe parandalon fatura te pjesshme. Shenimi i nje zgjidhjeje te mundshme nuk e ndryshon statusin PENDING.

## Vendimet e miratuara per katalogun dhe klientet

- Per `PADS`, cmimi `0.00` perdoret vetem si vlere teknike fillestare e katalogut, jo si cmim aktual i verifikuar. Ky vendim nuk autorizon ndryshimin ose rrumbullakimin e cmimit historik `0.001` ne invoice_items. Fatura `568158` nuk ka me pengesen e inicializimit te katalogut; 4 faturat me 0.001 mbeten PENDING.
- Per 8 klientet me shtete kontradiktore perdoret `country = NULL`: `12370`, `12394`, `12417`, `12422`, `12429`, `12431`, `12455`, `12457`. Nuk shpiket ose perzgjidhet nje shtet arbitrar; burimi i ruan vlerat origjinale.
- Pershkrimet numerike nuk perdoren si pershkrime produktesh. Rasti i identifikuar: fatura `572891`, StockCode `23343`, rreshti Excel `420393`, vlera `20713`. Kjo vlere ruhet ne burim dhe raport; nuk hiqet transaksioni.
- Per produktet pa pershkrim tekstual perdoret `NULL`; raporti identifikon 112 produkte te tilla. Per produktet e tjera perdoret pershkrimi i fundit tekstual jo bosh sipas rregullit te miratuar.
- Produktet e importuara kane `is_active = FALSE`. Inicializimi teknik nuk perben verifikim te katalogut.

Vendimet me siper jane miratuar ne kerkesen per kete dokument. Raporti ekzistues mbetet nje fotografi e planifikimit para ketyre vendimeve; nuk eshte ndryshuar. Asnje vendim ketu nuk autorizon ndryshimin e rekordeve ekzistuese.

## Checklist para perfundimit te projektit

- [ ] Verifiko integritetin e burimit me XLSX SHA-256 `43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d`.
- [ ] Rakordo regjistrin: 49 numra faturash unike dhe 3 471 rreshta burimore; kontrollo qe kategorite nuk mbivendosen.
- [ ] Shqyrto secilen nga 49 faturat me rreshtat dhe vlerat e raportit origjinal.
- [ ] Dokumento vendimin, arsyetimin, personin miratues dhe daten per secilen fature; mos e sheno te zgjidhur pa prova.
- [ ] Konfirmo trajtimin e dy faturave me cmime negative pa ndryshuar shenjen ose vleren origjinale.
- [ ] Konfirmo trajtimin e kater faturave me 0.001; mos ngaterro cmimin historik me inicializimin teknik 0.00 te PADS.
- [ ] Konfirmo nje vendim te shprehur per secilen nga 43 faturat me disa kohe burimore.
- [ ] Kontrollo zbatimin e country = NULL per 8 klientet, pershkrimet tekstuale/NULL dhe is_active = FALSE.
- [ ] Para cdo importimi, kontrollo skemen dhe FK/UNIQUE/CHECK pa ndryshime strukturore te paautorizuara.
- [ ] Kerko miratim te vecante per importimin; ky dokument nuk e nis ate.
- [ ] Ruaj faturat te plota dhe te gjitha shfaqjet identike, sasite negative te vlefshme, cmimet zero dhe cmimet historike te sakta.
- [ ] Krahaso 5 faturat ekzistuese dhe 69 rreshtat me burimin; mos i krijo perseri dhe mos i ndrysho.
- [ ] Verifiko per cdo batch numrin e faturave/rreshtave, FK dhe totalet me shenje para COMMIT; perdor ROLLBACK ne konflikt.
- [ ] Testo riekzekutimin: zero rekorde te reja per faturat e perputhura plotesisht; ndalo ne fatura te pjesshme ose kontradiktore.
- [ ] Rakordo importimin perfundimtar me 25 900 fatura dhe 541 909 rreshta burimore: te importuara plus te perjashtuara duhet te japin totalin, pa humbur rreshta identike.
- [ ] Konfirmo qe nuk jane krijuar users, payments ose payment_documents dhe nuk jane shpikur statuse pagesash.
- [ ] Nese ndonje fature mbetet PENDING ne dorezim, mbaj paralajmerimin per importim te paplote dhe dokumento perjashtimin e miratuar; mos e deklaro dataset-in te importuar plotesisht.

Ky dokument nuk permban kredenciale. Databaza dhe raportet ekzistuese nuk jane ndryshuar gjate krijimit te tij.
