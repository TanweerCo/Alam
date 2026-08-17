from odoo import models, fields, api
from datetime import date, timedelta
import base64

class ResCompany(models.Model):
    _inherit = 'res.company'

    name_ar = fields.Char(string="Name In Arabic", tracking=True)
    corporate_tax = fields.Char(string="Corporate Tax", tracking=True)
    effective_reg_date = fields.Date(string="Effective Registration Date", tracking=True)
    corporit_tax_date = fields.Date(string="Corporate Tax Date", tracking=True)
    commercial_license = fields.Char(string="Commercial License", tracking=True)
    commercial_license_expiry_date = fields.Date(string="Expiry Date", tracking=True)

    @api.model
    def check_commercial_license_expiry(self):
        today = date.today()
        threshold_date = today + timedelta(days=10)

        companies = self.search([
            ('commercial_license_expiry_date', '=', threshold_date)
        ])

        mail_template = self.env['mail.mail']


        for company in companies:
            # logo_data = base64.b64encode(company.logo).decode() if company.logo else ""
            # logo_html = f'<img src="data:image/png;base64,{logo_data}" alt="Company Logo" style="max-width:150px;"/>'

            message = f"⚠️ Warning: Your Commercial License ({company.commercial_license}) Will Expire on {company.commercial_license_expiry_date}!"
            company.message_post(body=message, subject="⚠️ Warning: Trade License Expires Soon!", message_type="notification")

            mail_values = {
                'subject': " Warning: Trade License Expires Soon!",
                'body_html': f"""
                    <div style="text-align:center;">
                     <h2> Warning: Trade License Expires Soon!</h2>
                    </div>
                    <p>Hello {company.name},</p>
                    <br/>
                    <p>Attention: Your Commercial License (<strong>{company.commercial_license}</strong>) Will Expire on <strong>{company.commercial_license_expiry_date}</strong>.</p>
                    <p>Please Renew it as Soon as Possible to a Void any Legal Issues.</p>
                    <br/>
                    <p>Best Regards,</p>
                    <p><strong>Management Team</strong></p>
                    <p>Scheduled Message From <strong>{company.name}</strong> System</p>
                """,
                'email_to': company.email or 'admin@example.com',
                'email_from': self.env.user.company_id.email or 'no-reply@example.com',
            }

            mail = mail_template.create(mail_values)

            mail.send()
