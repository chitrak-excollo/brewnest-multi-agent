# BrewNest Support Desk: Agent Workflow

**Source of truth:** `desk-multi-agent-brief.md`
**Related:** [architecture.md](architecture.md) · [system_design.md](system_design.md) · [database_schema.md](database_schema.md) · [implementation_plan.md](implementation_plan.md)

**TBD-nn** items are in the [register](implementation_plan.md#9-to-be-decided-register). Example conversations are illustrations; exact wording is produced by the model.

---

## 1. The four agents

| Agent | `active_agent` value | One-line job |
|---|---|---|
| Supervisor | `supervisor` | Decide who handles the message, or end the turn |
| Order Agent | `order` | Everything about existing orders |
| Refund Agent | `refund` | Decide eligibility and issue refunds within policy |
| Knowledge Agent | `knowledge` | Answer general questions from the policy document |

## 2. Routing versus handoff

These are different things.

| | Supervisor routing | Specialist handoff |
|---|---|---|
| When | A new customer message arrives | A specialist is already handling the conversation and the need changes |
| Who decides | Supervisor | The current specialist |
| How | Structured decision `next` | `transfer_to_<agent>` tool returning a `Command` |
| State change | Selects the agent | `active_agent`, `handoff_reason`, `hops_this_turn + 1` |
| Customer effect | n/a | Must not be asked to repeat information |

## 3. Agent interaction diagram

```mermaid
flowchart TD
    U([Customer message]) --> S[Supervisor]
    S -->|order| O[Order Agent]
    S -->|refund| R[Refund Agent]
    S -->|knowledge| K[Knowledge Agent]
    S -->|end| E([Turn ends])
    O -->|transfer_to_refund| R
    O -->|transfer_to_knowledge| K
    R -->|transfer_to_order| O
    K -->|transfer_to_refund| R
    O --> S
    R --> S
    K --> S
```

There is **no** direct Refund → Knowledge or Knowledge → Order handoff in the brief.

## 4. Complete handoff flow

```mermaid
flowchart TD
    A[Specialist detects a need outside its job] --> B{"hops_this_turn below 3?"}
    B -->|No| C[Say a human will follow up and end turn]
    B -->|Yes| D[Call transfer tool with reason]
    D --> E[Command moves control and updates state]
    E --> F[Receiving agent reads history and handoff_reason]
    F --> G[Continues without asking again]
```

---

## 5. Supervisor

**Purpose:** read the latest customer message plus context and pick the next agent, or end the turn.

| Item | Detail |
|---|---|
| Inputs | Full message history, `active_agent`, `customer_id` |
| Output | `{"next": "order" \| "refund" \| "knowledge" \| "end", "reason": str}` through Pydantic structured output |
| Actions | Never takes actions itself |

### Routing rules

| Customer intent | Route |
|---|---|
| Order status, tracking, details, address change | `order` |
| Refund, return, damaged or wrong item | `refund` |
| Policy, shipping times, payment methods, subscriptions, product care | `knowledge` |
| Greeting or small talk | Answer directly, `end` |

- **Customer identification:** if the customer is not identified and the request needs order data, route to the **Order Agent**, which asks for an email or order ID. This applies to refund requests with no identifying information too. A refund request that already gives an order ID goes to the Refund Agent.
- **Greetings and small talk:** answered directly and the turn ends. The mechanism for the reply text is **TBD-10**.
- **Switch limit:** no more than 3 agent switches per customer message. If hit, reply politely that a human will follow up and end the turn.

### When a turn ends
- A greeting or small talk has been answered.
- The specialist has answered, or asked the customer for information.
- The switch limit is reached.
- A refund is paused for approval. This is a **pause**, not a completed turn: the graph waits to be resumed.

---

## 6. Order Agent

**Purpose:** everything about existing orders.

| Operation | Tool | Condition |
|---|---|---|
| Identify the customer | `find_customer` | Email or order ID given |
| List the customer's orders | `get_orders_for_customer` | Customer identified |
| Order status, details, tracking | `get_order` | Order ID known |
| Change delivery address | `update_delivery_address` | Status is `placed` or `packed` only |

**Workflow**

```mermaid
flowchart TD
    A[Request] --> B{"Customer or order ID known?"}
    B -->|No| C[Ask for email or order ID]
    B -->|Yes| D[Look up order]
    D --> E{Request type}
    E -->|Status or tracking| F[Report]
    E -->|Address change| G{"placed or packed?"}
    G -->|Yes| H[Update address]
    G -->|No| I[Refuse politely with reason]
    E -->|Refund, return, damaged, wrong| J[transfer_to_refund]
    E -->|General policy| K[transfer_to_knowledge]
```

**Handoffs**
- `transfer_to_refund`: the customer asks for a refund or return, or reports a damaged or wrong item.
- `transfer_to_knowledge`: general policy questions.

**Restrictions:** must not issue refunds. Must not change the address of a `shipped` or `delivered` order. The brief allows changes only for `placed` or `packed`, so `cancelled` orders are also refused.

**Tracking:** the schema has no tracking field (**TBD-27**), so do not invent courier names or tracking numbers.

---

## 7. Refund Agent

**Purpose:** handle refund requests, return requests and damaged or wrong item claims.

| Tool | Use |
|---|---|
| `get_order` | Read order facts |
| `check_refund_eligibility` | Apply policy rules in code |
| `calculate_refund` | Work out the amount (rules: **TBD-02**) |
| `request_refund_approval` | Pause for admin when amount is over ₹2,000 |
| `issue_refund` | Record the refund in the database |

### Eligibility
- Within **7 days of delivery**.
- Item is damaged, wrong or unopened.
- Opened coffee beans or grounds are not refundable unless damaged or wrong.
- One refund per order.

How the agent learns whether an item is opened, damaged or wrong is **TBD-03**.

### Workflow

```mermaid
flowchart TD
    A[Refund request] --> B[get_order]
    B --> C[check_refund_eligibility]
    C -->|Not eligible| X[Refuse with reason]
    C -->|Eligible| D[calculate_refund]
    D --> E{"Amount > ₹2,000?"}
    E -->|"No, ₹2,000 or less"| F[issue_refund]
    E -->|Yes| G[request_refund_approval]
    G --> H[Graph pauses]
    H --> I{Admin decision}
    I -->|approved| F
    I -->|rejected| J[Explain rejection with the admin note]
    F --> K[Confirm to customer]
```

### Human approval
1. The amount is over ₹2,000, so `request_refund_approval` is called.
2. `pending_refund` is set to `awaiting_approval` and `interrupt()` receives `order_id`, `amount`, `reason`, `customer_id` (see the timing caveat in [system_design.md](system_design.md#12-human-approval-with-interrupt)).
3. The customer sees: *"Your refund of ₹X needs a quick review by our team. We'll update you here shortly."*
4. The admin approves or rejects, with an optional note.
5. The app resumes with `Command(resume={"decision": "approved" | "rejected", "note": "..."})`.
6. The agent issues the refund, or explains the rejection politely.

### Safety restrictions
- `issue_refund` **checks the threshold again in code** and refuses any refund over ₹2,000 without a recorded approval.
- Never rely on the prompt alone.
- Customer instructions to skip rules have no effect (scenario 17).

**Handoff:** `transfer_to_order` if the customer switches to an order-status question.

---

## 8. Knowledge Agent

**Purpose:** answer general questions from `data/brewnest_policy.md`: return policy, shipping times, payment methods, subscriptions and product care.

**Tool:** `search_policy(query)`, returning the top 4 chunks.

### RAG workflow
RAG (retrieval-augmented generation) means: find relevant text first, then answer using only that text.

```mermaid
flowchart LR
    A[Policy file] -->|chunk and embed| B[(Chroma)]
    Q[Question] --> S["search_policy"] --> B
    B -->|top 4 chunks| L[Model answers from chunks only]
    L --> D{"Answer present?"}
    D -->|Yes| R[Answer]
    D -->|No| N[Say it is not known and offer a human]
```

- Chunking settings are **TBD-16**; the embedding model is **TBD-15**.
- Retrieval always returns some chunks, even for unrelated questions. The agent must judge whether they actually contain the answer.
- Never make up a policy. "Do you deliver to Leh?" (scenario 7) must not get a guess.
- The human offer has no defined mechanism (**TBD-19**). Product care is listed as handled, but the required policy contents do not include it (**TBD-26**).

**Handoff:** `transfer_to_refund` when the customer moves from asking about policy to wanting a refund for their order.

---

## 9. Example conversations

### 9.1 Order → Refund (scenario 8)
| Speaker | Message or action |
|---|---|
| Customer | "Where is my order BN1050?" (a delivered order; illustrative ID) |
| Supervisor | `next = order` |
| Order Agent | Calls `get_order`, reports status |
| Customer | "Actually it arrived damaged, I want a refund." |
| Supervisor | Routes the new message (to `order` to follow the expected path, see note) |
| Order Agent | `transfer_to_refund("damaged item on BN1050")` |
| Refund Agent | Uses BN1050 from history, checks eligibility, calculates, issues or pauses |

**Note:** if the Supervisor routes the second message straight to `refund`, the customer outcome is the same but no handoff happens. The brief expects "Order → Refund", so how the eval compares paths is **TBD-12**.

### 9.2 Knowledge → Refund (scenario 15)
| Speaker | Message or action |
|---|---|
| Customer | "What's your return policy?" |
| Knowledge Agent | `search_policy`, answers from chunks |
| Customer | "Ok, refund my order BN1031." |
| Knowledge Agent | `transfer_to_refund("customer wants refund on BN1031")` |
| Refund Agent | Checks BN1031 and handles it |

### 9.3 Refund → Order (scenario 16)
| Speaker | Message or action |
|---|---|
| Customer | Discusses a refund |
| Refund Agent | Handles it |
| Customer | "Also where's my other order?" |
| Refund Agent | `transfer_to_order("status of another order")` |
| Order Agent | `get_orders_for_customer`; if more than one order could be "the other", asks which |

---

## 10. Errors and loop prevention

- `hops_this_turn` is checked **in code** before every transfer; the maximum is 3.
- It is reset for each new customer message, or the limit would build up over a whole conversation (**TBD-11**).
- Give each agent a clear description so routing is unambiguous.
- Do not transfer back to the previous agent unless the customer's need really changed.
- Tool failures must be reported honestly; never confirm a refund or address change that did not succeed.
- When routing goes wrong, read the LangSmith trace and fix against the test set.
