---
name: pmais-poliedro-scraping
description: Use when scraping Poliedro P+ / P+ Conteúdo APIs - login, list endpoints and SAS PDF downloads
---
---
name: pmais-poliedro-scraping
description: Use when scraping Poliedro P+ / P+ Conteúdo APIs - login, list endpoints and SAS PDF downloads
tags: scraping
---
# P+ / Poliedro scraping

## When to Use
Any task extracting data or PDFs from pmais.p4ed.com, pmais-conteudo.p4ed.com, or other Poliedro P+ microfrontends.

## Procedure Steps
1. Do not start at pmais-redacao.p4ed.com for the Balcão. The correct page is https://pmais-conteudo.p4ed.com/redacao/balcao; the other host is a different app.
2. Authenticate headlessly with a Keycloak Resource Owner Password Credentials grant:
   POST https://poliedro-api.p4ed.com/sso/auth/realms/poliedro/protocol/openid-connect/token
   Content-Type: application/x-www-form-urlencoded
   body: client_id=pmais&grant_type=password&username=<login>&password=<pw>&scope=openid
   A 200 response carries access_token (JWT, azp=pmais). The app login endpoint /pmais/api/v1/login is a dead end (401 "authorization code must be present" / 400 "applicationId field is required").
3. Use cloudscraper.create_scraper() for all HTTP. Keep credentials in a gitignored .env, never in code.
4. Fetch metadata in one call:
   POST https://poliedro-api.p4ed.com/gestor/recursos/bff/v1/resource/all-proposal-desk
   Bearer JWT; JSON body: {"page":1,"itemsPerPage":1000,"segmentsIds":[1],"gradesIds":[18],"targetAudienceIds":[2],"schoolYears":[],"months":[],"textGenreIds":[],"evaluatingBoardIds":[],"regionsIds":[]}
   Response: {"totalRegisters":482,"data":[...]}. Each item has id, name, description, resourcePath (PDF URL) and a resourceProposalDesk object with themeNumber, publicationDate, textGenre, regions, evaluationBoard.
5. Get a SAS key once per bulk run:
   POST https://poliedro-api.p4ed.com/gestor/recursos/bff/v1/file/sas-key
   Bearer JWT; body {"containerBlobId":1}. Response is a RAW SAS query string, not JSON.
6. Download each PDF: GET resourcePath + "?" + sas. Expect 200 application/octet-stream and body starting %PDF-1.7. Without SAS the same URL returns 404 XML. SAS expires in hours; refresh on 403/404.
7. Verify with counts and magic bytes: 482 unique ids, 482 unique resourcePaths, every file starts %PDF.

## Pitfalls
- The PDF is NOT embedded as base64 in the HAR in this app. The list API exposes a direct blob URL; SAS query is the only gate. The older textbook HAR trick maps to the SAS mechanism, not to base64 extraction.
- Direct navigation to pmais-conteudo.p4ed.com/redacao/balcao without the app redirect sends you to the dashboard. Enter via the P+ Conteúdo resource on the dashboard if driving a browser.
- In a browser, patching fetch/XHR to capture request bodies works, but CDP clicks are flaky; element.click() via page JS is reliable.
- itemsPerPage=1000 avoids crawling 482 detail pages. The filters in the body are the Balcão defaults; changing them changes the row set.

## Verification Steps
- python auth_login.py -> HTTP 200 + TOKEN_ACQUIRED.
- List call -> totalRegisters=482, rows=482.
- SAS POST -> HTTP 200, ~105 char query string.
- PDF GET -> %PDF-1.7 magic, non-zero byte length.
- Counting command -> 482 PDF files on disk.