# Build plan

**Idea:** A small SaaS that lets freelancers create, send and track invoices as PDFs  
**Stack:** python · **Your licence:** MIT

**6** of 6 components can reuse existing open source; **0** need new code.

## ✅ Licence compatibility

No conflicts found between the chosen components and your licence.

## Components

| Component | Pick | How | Licence | Health |
|---|---|---|---|---|
| Web API framework | [fastapi](https://github.com/fastapi/fastapi) | 📦 depend | MIT | active 1d ago |
| User authentication | [PyJWT](https://github.com/jpadilla/pyjwt) | 📦 depend | MIT | active 69d ago |
| PDF invoice rendering | [weasyprint](https://weasyprint.org/) | 📦 depend | BSD-3-Clause | active 89d ago |
| Transactional email | [fastapi-mail](https://pypi.org/project/fastapi-mail/) | 📦 depend | MIT | active 106d ago |
| Background jobs | [rq](https://pypi.org/project/rq/) | 📦 depend | BSD-2-Clause | active 8d ago |
| Payment links | [stripe](https://pypi.org/project/stripe/) | 📦 depend | MIT | active 17d ago |

## Details

### Web API framework
_HTTP API with request validation and OpenAPI docs_

**Pick:** [fastapi](https://github.com/fastapi/fastapi) — FastAPI framework, high performance, easy to learn, fast to code, ready for production

Alternatives: [litestar](https://github.com/litestar-org/litestar) (MIT), [Flask](https://github.com/pallets/flask/) (BSD-3-Clause)

### User authentication
_Email/password signup, login and JWT sessions_

**Pick:** [PyJWT](https://github.com/jpadilla/pyjwt) — JSON Web Token implementation in Python

Alternatives: [Authlib](https://github.com/authlib/authlib) (BSD-3-Clause), [fastapi-users](https://github.com/fastapi-users/fastapi-users) (MIT)

### PDF invoice rendering
_Turn an HTML/Jinja invoice template into a PDF_

**Pick:** [weasyprint](https://weasyprint.org/) — The Awesome Document Factory

Alternatives: [reportlab](https://www.reportlab.com/) (BSD-3-Clause), [xhtml2pdf](https://github.com/xhtml2pdf/xhtml2pdf) (Apache-2.0)

### Transactional email
_Send invoice emails with attachments_

**Pick:** [fastapi-mail](https://pypi.org/project/fastapi-mail/) — Simple lightweight mail library for FastApi

Alternatives: [yagmail](https://github.com/kootenpv/yagmail) (MIT)

### Background jobs
_Send reminders for overdue invoices on a schedule_

**Pick:** [rq](https://pypi.org/project/rq/) — RQ is a simple, lightweight, library for creating background jobs, and processing them.

Alternatives: [celery](https://docs.celeryq.dev/) (BSD-3-Clause), [dramatiq](https://github.com/Bogdanp/dramatiq) (LGPL-3.0-only), [APScheduler](https://pypi.org/project/apscheduler/) (MIT)

### Payment links
_Let clients pay an invoice online_

**Pick:** [stripe](https://pypi.org/project/stripe/) — Python bindings for the Stripe API

## Your licence obligations

- fastapi: Keep the copyright notice and licence text.
- PyJWT: Keep the copyright notice and licence text.
- weasyprint: Keep the copyright notice and licence text.
- weasyprint: Don't use the authors' names to endorse your product.
- fastapi-mail: Keep the copyright notice and licence text.
- rq: Keep the copyright notice and licence text.
- stripe: Keep the copyright notice and licence text.

---
_Automated licence analysis is a starting point, not legal advice. Verify licences in the source repository and consult a lawyer for anything you ship._
