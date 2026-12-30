# Connect Freshdesk

You need a plan or a trial that allows API calls and webhooks. A trial allows 50 calls a minute, and a ticket needs about five.

1. **Key.** Open your profile settings as an agent who may see all tickets, and copy the API key. Set `FRESHDESK_URL` (such as `https://example.freshdesk.com`) and `FRESHDESK_API_KEY`.
2. **Secret.** Make one with `openssl rand -hex 32` and set it as `WEBHOOK_SECRET`.
3. **Webhook.** Under Admin > Workflows > Automations > Ticket Creation, add a rule with the action *Trigger Webhook*:
   - Type `POST`, address `https://<your address>/webhooks/freshdesk`
   - Custom header `X-Webhook-Secret: <the secret>`. Freshdesk skips the call if there are spaces in the wrong place.
   - Encoding JSON, content *Advanced*: `{"ticket_id": {{ticket.id}}}`. If the placeholder gives `INC-12` or `#12` instead of a number, use the one for the plain number.
4. **Try it.** Write a ticket as a customer. The draft appears on the page within a minute. Approve it, and look at the ticket as an agent and as the customer. The customer must not see the note.

If our service is down, Freshdesk repeats the call every 30 minutes, up to 48 times. A ticket that arrives twice is drafted once.
