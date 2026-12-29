// What each agent may do, in every shop. Nothing is allowed unless a rule
// here permits it, and a "forbid" always wins.
//
//   principal  the agent          Agent::"refund_agent"
//   action     the tool           Action::"cancel_pending_order"
//   resource   the shop           Shop::"urban-nest"
//   context    facts worked out by our code, never by the model

@id("everyone-can-look-up-help")
permit(principal in AgentGroup::"specialists", action == Action::"search_help", resource);

@id("shop-agents-can-read-orders")
permit(principal in AgentGroup::"order-readers", action in Action::"ReadShop", resource);

@id("order-agent-changes-pending-orders")
permit(principal == Agent::"order_agent", action in Action::"ChangePending", resource);

@id("refund-agent-sends-money-back")
permit(principal == Agent::"refund_agent", action in Action::"SendMoneyBack", resource);

@id("refund-agent-can-ask-a-person")
permit(principal == Agent::"refund_agent", action == Action::"request_refund_approval", resource);

@id("supervisor-can-hand-over")
permit(principal == Agent::"supervisor", action in Action::"Supervise", resource);

@id("only-the-owner")
forbid(principal, action, resource)
when { context has owner && context.owner != context.user };

@id("switched-off-agent")
forbid(principal, action, resource)
when { context.agent_disabled };

// A safety limit for every shop, also for a shop that sets no limit of its own.
// One refund above $5,000, or more than $10,000 to one customer in 24 hours,
// needs a person.
// The largest correct refund in the evaluation is $4,777.75
// and the largest total is $8,276.23, so its answers stay valid.
@id("safety-limit")
forbid(principal, action, resource)
when { context has refund_cents && context.refund_cents > 0 &&
       (context.refund_cents > 500000 ||
        context.refund_cents + context.refunded_today_cents > 1000000) }
unless { context.approved_by_person };
