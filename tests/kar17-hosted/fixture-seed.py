"""Run only through stock Odoo shell against the new, scope-owned database.

No input from the local fixture is used.  Failure must abort setup; a later
independent GET and service identity check are required before browser work.
"""
TITLE = 'Kareero Fixture — Synthetic Research Associate'
EXCERPT = 'Synthetic vacancy for the local Kareero recruitment fixture.'
ORIGIN = 'http://127.0.0.1:18669'

jobs = env['hr.job'].sudo()
websites = env['website'].sudo().search([])
marker = env.ref('kareero_fixture.published_test_job', raise_if_not_found=False)
if jobs.search_count([]) != 0 or len(websites) != 1 or marker:
    raise RuntimeError('FRESH_SEED_PRECONDITION')
counts = {name: env[name].sudo().search_count([]) for name in
          ('hr.applicant', 'mail.mail', 'mail.message', 'mail.notification', 'ir.mail_server')}
if any(counts[name] != 0 for name in ('hr.applicant', 'mail.mail', 'mail.notification', 'ir.mail_server')):
    raise RuntimeError('FRESH_SEED_PRECONDITION')
env['ir.config_parameter'].sudo().set_param('web.base.url', ORIGIN)
job = jobs.with_context(tracking_disable=True, mail_create_nosubscribe=True).create({
    'name': TITLE,
    'website_description': '<p>' + EXCERPT + '</p>',
    'website_id': websites.id,
    'is_published': True,
})
env['ir.model.data'].sudo().create({
    'module': 'kareero_fixture', 'name': 'published_test_job',
    'model': 'hr.job', 'res_id': job.id, 'noupdate': True,
})
marker = env.ref('kareero_fixture.published_test_job', raise_if_not_found=False)
if (job.id != 1 or jobs.search_count([]) != 1 or not job.is_published
        or job.name != TITLE or job.website_id.id != websites.id
        or str(job.website_description).strip() != '<p>' + EXCERPT + '</p>'
        or not marker or marker.id != job.id or marker._name != 'hr.job'
        or any(env[name].sudo().search_count([]) != count for name, count in counts.items())):
    raise RuntimeError('FRESH_SEED_MISMATCH')
env.cr.commit()
print('SYNTHETIC_SEED_COMMITTED')
