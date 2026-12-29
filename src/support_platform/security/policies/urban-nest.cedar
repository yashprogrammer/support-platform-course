// Urban Nest's own hard limits. Money is in cents.

// Refunds above $200 need a person. The total
// covers everything refunded
// automatically to this customer in the last 24 hours, so splitting one large
// refund into small ones does not help.
@id("refund-limit")
forbid(principal, action, resource == Shop::"urban-nest")
when { context has refund_cents && context.refund_cents > 0 &&
       context.refund_cents + context.refunded_today_cents > 20000 }
unless { context.approved_by_person };

// Returns and exchanges close 30 days after delivery. Nobody can approve past
// this in the chat.
@id("return-window")
forbid(principal, action in Action::"AfterDelivery", resource == Shop::"urban-nest")
when { context has days_since_delivery && context.days_since_delivery > 30 };
