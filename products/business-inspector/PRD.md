# Business inspector  
# Product Requirements Document: Business Inspector  
  
**Product name:** Business Inspector    
**Document status:** Baseline PRD for product definition, implementation specification, and delivery planning    
**Version:** 0.6    
**Date:** 2026-07-29    
**Owner:** John Erik Viklund    
  
---  
  
## 1. Executive summary  
  
Business Inspector is a diagnostic-first product for small, owner-managed businesses. It evaluates the end-to-end digital customer experience through four independently shippable product areas:  
  
1. **Discoverability Inspector:** Can prospective customers find the business?  
2. **Conversion Inspector:** Can they understand, choose, and start using or purchasing its product or service?  
3. **Self-Service Inspector:** Can they find trustworthy answers without contacting the business?  
4. **Response Inspector:** What happens when they contact the business?  
  
The product begins when an owner or authorized representative requests a report and verifies its relationship to the business. After verification, Business Inspector performs a read-only review of publicly available business and website information and delivers a free, high-level Business Inspector Overview across all four areas. The Overview provides useful findings and actionable priorities without pretending to have the evidence depth of a specialist inspection.  
  
Each verified business also receives one complimentary Inspector Deep Dive in one area of its choice. The customer can then purchase one or multiple additional Deep Dives either as one-off reports or as recurring weekly, every two weeks, monthly, or other supported inspection schedules. The four inspectors share a business profile, evidence model, report format, competitor model, recommendation engine, and change history, but each deep-inspection product must be capable of being developed and shipped as a useful standalone product within a three-to-six-month release cycle.  
  
Business verification is a product boundary, not merely an active-test safety control. An arbitrary visitor must not be able to generate or access a Business Inspector report for a domain it does not own or represent. Separate, explicit consent is still required before an authorized synthetic customer test submits a form, sends an email, or otherwise interacts with the business.  
  
The intended commercial model is:  
  
1. **Verify the business relationship:** Confirm that the requester owns, operates, or is authorized to represent the business.  
2. **Free high-level diagnosis:** Deliver a useful Business Inspector Overview across all four areas.  
3. **Complimentary focus:** Let the verified business choose one free Inspector Deep Dive.  
4. **Paid expansion:** Sell additional Deep Dives individually, in multi-area bundles, or on a recurring schedule.  
5. **Evidence-backed active test:** Where applicable and separately authorized, measure response time, answer quality, follow-up, and conversion guidance.  
6. **Recurring improvement:** Deliver scheduled reports showing site improvements, regressions, competitor movement, new customer questions, and other relevant external changes.  
7. **Personalized resolution:** Give the customer an independent action plan, a tailored AI learning course, an assisted fix, or an appropriate managed product based on the verified findings.  
8. **Outcome verification:** Retest changed experiences and show whether the improvement resolved the original problem.  
  
This is deliberately not an all-in-one small-business platform. The initial commercial experience should include a verified free Overview with high-level coverage across all four areas, but the initial release must contain only one full Deep Dive product. It should create the diagnostic, question, competitor, learning, entitlement, and evidence foundations for later Deep Dive products without requiring all four at launch.  
  
---  
  
## 2. Strategic context  
  
Millions of small businesses have similar commercial needs: attract customers, explain an offer, collect inquiries, book work, answer questions, follow up, retain customers, and generate referrals. Many are managed by people with limited time or software expertise. They do not primarily want more tools; they want customer-facing processes that work without constant configuration.  
  
The broader opportunity is an automated commercial or customer-operations layer for small businesses. However, attempting to serve the complete lifecycle would create excessive scope, integration complexity, support burden, and competition with established website, commerce, CRM, payment, and accounting platforms.  
  
The chosen entry point is therefore an automated diagnostic product. This follows a proven pattern:  
  
> **Business verification -> free Overview -> complimentary Deep Dive -> paid one-off or recurring inspections -> resolution and retesting**  
  
Boring Marketing is a useful reference for this pattern. Its free AI-visibility audit diagnoses a problem using only a website domain, produces a shareable report, and leads into a recurring paid agent that monitors and addresses the identified gaps. The lesson is not to copy its SEO/AEO subject matter, but to use a standardized automated report as both a useful product and an acquisition mechanism.  
  
Business Inspector applies the same pattern to the complete outside-in customer experience: being found, being chosen, getting started, finding help, and receiving a response.  
  
The four inspection areas are a product portfolio, not a single-release scope. They should be launched one by one, reuse the same underlying platform, and make the next inspector easier to build and sell. Cross-cutting recurring reports, personalized AI enablement, and social-question intelligence deepen the value of each inspector without turning the product into a general-purpose agency.  
  
---  
  
## 3. Problem statement  
  
Small service businesses frequently lose prospective customers because of avoidable failures in their online customer journey:  
  
- Relevant pages are not indexed or visible for realistic customer searches.  
- Competitors are easier to discover in conventional search or AI-assisted discovery.  
- The offer is unclear or difficult to understand.  
- The business compares poorly with relevant competitors on clarity, trust, proof, or ease of starting.  
- Contact, quote, and booking paths are hard to find or use.  
- Signup, trial, or purchase paths contain unnecessary friction.  
- Forms contain unnecessary friction or fail silently.  
- Important customer questions are unanswered.  
- Answers exist but are difficult to find, incomplete, inconsistent, or outdated.  
- New questions and changing customer concerns appear in public communities before the website addresses them.  
- Trust signals are missing or weak.  
- Inquiries are not acknowledged.  
- Responses arrive too slowly.  
- Responses are generic, incomplete, or fail to provide a next step.  
- Leads receive no follow-up.  
- The business does not know where or how customers are being lost.  
  
Existing analytics often show traffic, clicks, rankings, or form submissions but do not explain the complete experience of a prospective customer or how that experience compares with alternatives. Point solutions tend to separate SEO, conversion, content, social listening, and response operations. Traditional research, mystery shopping, and consulting can provide richer insight but are often too expensive, manual, or infrequent for a 2-20-person business.  
  
Even when a report identifies a real problem, the customer may not know how to fix it. Some want a ready-made improvement, while technically curious owners may prefer to use modern AI tools themselves. Generic courses and prompt libraries do not translate a specific business finding into a safe, practical workflow. Business Inspector must therefore connect each finding to an appropriate resolution path and then verify the result.  
  
From the provider side, it is also difficult to sell lead-response, customer-service, marketing, or retention products without first establishing that the business has a relevant problem. Generic cold outreach lacks credibility, and asking the business to configure software before seeing value creates friction.  
  
The product must close both gaps: provide a credible outside-in diagnosis and create a trustworthy path from diagnosis to an appropriate solution.  
  
---  
  
## 4. Product vision  
  
> Give every small business an affordable, continuously available customer-experience inspector that shows whether customers can find it, choose it, get started, help themselves, and receive a useful response—and then helps the business make and verify the right improvements.  
  
Long term, the product can become the diagnostic layer of a broader customer-lifecycle automation platform. It should identify problems first and automate only the workflows that customers explicitly choose to improve.  
  
---  
  
## 5. Goals  
  
### 5.1 Customer goals  
  
- Verify once that the requester is authorized to review the business.  
- Receive a free high-level assessment across all four inspection areas.  
- Choose one inspection area for a complimentary evidence-rich Deep Dive.  
- Add one or multiple paid Deep Dives as one-off reports or recurring inspections.  
- Explain the business's online customer journey in plain language.  
- Assess discoverability, conversion, self-service, and response as distinct but connected experiences.  
- Compare the business with relevant competitors using equivalent test scenarios.  
- Identify conversion and customer-experience problems using captured evidence.  
- Show what a real prospective customer is likely to encounter.  
- Measure response time and response quality after explicit authorization.  
- Prioritize a small number of actions instead of presenting an overwhelming dashboard.  
- Allow the business to retest improvements and monitor important journeys over time.  
- Surface newly emerging customer questions from relevant public social and community sources.  
- Convert verified findings into a personalized, outcome-focused AI learning path when the customer wants to fix the issue independently.  
- Make relevant fixes easy to understand, approve, and adopt.  
  
### 5.2 Business goals  
  
- Create a low-friction, personalized acquisition mechanism.  
- Prevent arbitrary third parties from requesting or accessing reports for businesses they do not control.  
- Use the free Overview and complimentary Deep Dive to demonstrate value before asking for payment.  
- Qualify prospects using demonstrated problems rather than generic assumptions.  
- Establish trust before asking the customer to configure or buy automation.  
- Generate recurring revenue from monitoring and selected automation.  
- Build reusable infrastructure, data, and evaluation methods for later products.  
- Support a free high-level four-area Overview, one complimentary Deep Dive per verified business, and paid one-off or recurring Deep Dives across one or multiple areas.  
- Launch the four inspector products sequentially rather than requiring an all-at-once platform release.  
- Keep onboarding, support, and operational effort low enough for a solo operator.  
- Create a product that can be adapted to additional service-business verticals without rebuilding its core.  
  
### 5.3 First-release goals  
  
- Establish the shared business profile, crawl, evidence, scoring, reporting, recommendation, and history foundations.  
- Verify business authority before generating or revealing customer-requested reports.  
- Produce a free Business Inspector Overview using high-level checks across all four areas, with clear evidence-depth limitations.  
- Select one of the four inspector products for the first deep-inspection release through concierge validation.  
- Complete one bounded inspection for one business website and, where relevant, its selected competitors.  
- Grant the verified business one complimentary Deep Dive entitlement for the selected available inspection area.  
- Produce a useful, shareable, evidence-backed Deep Dive for the selected inspection area.  
- Support purchase and entitlement foundations for later one-off and recurring Deep Dives.  
- Recommend specific improvements based on observed evidence.  
- Offer at least two resolution paths: an independent action plan and a productized provider-assisted option.  
- Retest the same inspection after a customer change and show the delta.  
  
If Response Inspector is selected first, the release must additionally capture explicit authorization, execute one controlled email or website-form inquiry, measure acknowledgement and meaningful-response timing, and evaluate the reply against a transparent rubric.  
  
---  
  
## 6. Non-goals  
  
The initial product will not:  
  
- Build or replace complete websites.  
- Replace Shopify, WooCommerce, Etsy, booking platforms, CRMs, payment systems, or accounting systems.  
- Manage advertising budgets or autonomously publish marketing campaigns.  
- Place voice calls in the MVP.  
- Send social-media direct messages in the MVP.  
- Make purchases, submit payments, or create real orders.  
- Reserve real appointments or consume scarce inventory.  
- Submit undisclosed fake leads to businesses that have not authorized active testing.  
- Let an unverified visitor generate, view, or redeem a report for an arbitrary third-party domain.  
- Treat control of a domain as automatic permission to perform active synthetic tests.  
- Provide a general-purpose chatbot or customer-service platform.  
- Provide a complete lead-management or CRM pipeline.  
- Replace full-featured SEO, social-listening, learning-management, or website-content-management platforms.  
- Automatically change a customer website, publish social content, or reply in public communities without explicit approval and an approved integration.  
- Promise that every social question is representative of the customer population.  
- Support every business category, country, and language at launch.  
- Guarantee revenue, conversion improvement, search ranking, or response behavior.  
- Manipulate findings to create a sales opportunity.  
  
---  
  
## 7. Target market  
  
### 7.1 Primary customer profile  
  
The initial customer is an owner-managed or manager-led service business with:  
  
- Approximately 2-20 employees.  
- Appointment-, inquiry-, or quote-based customer acquisition.  
- At least 20-100 meaningful inquiries per month, subject to validation.  
- An average new-customer value high enough that recovering one customer can justify several months of subscription fees.  
- No dedicated customer-experience or marketing-operations team.  
- Customer contact through a website form, email, phone, booking link, or social channel.  
- Repeat, referral, or long-term customer value.  
- A website and identifiable online business presence.  
  
Potential verticals include automotive detailing and independent vehicle services, home cleaning, landscaping, HVAC and trades, beauty and wellness, photographers and event services, pet care, and selected professional services.  
  
### 7.2 Initial vertical  
  
The first vertical is **not yet selected**. Selection must occur before the implementation specification is finalized.  
  
The initial vertical should score well on:  
  
- Value of one additional converted lead.  
- Frequency of inbound inquiries.  
- Importance of response speed and follow-up.  
- Repeat or referral potential.  
- Low regulatory risk.  
- Similarity of services and inquiry scenarios across businesses.  
- Availability of public websites and contact paths.  
- Ease of reaching owners through a repeatable acquisition channel.  
- Limited dependence on complex or proprietary booking systems.  
  
Healthcare, legal, financial, emergency, and other highly regulated or high-consequence services should not be the first vertical.  
  
### 7.3 Buyers and users  
  
| Role | Need |  
| --- | --- |  
| Owner/operator | Understand lost opportunities and approve improvements without learning a complex tool. |  
| Office manager | Verify inquiry handling, response times, and follow-up consistency. |  
| Marketing generalist | Improve conversion paths and connect marketing activity to actual customer handling. |  
| Multi-location manager, later | Compare journey performance across locations and identify operational variation. |  
  
### 7.4 Secondary market  
  
Agencies and consultants may eventually use the product to audit or monitor client businesses. This is a potential later distribution channel, not an MVP requirement.  
  
---  
  
## 8. Jobs to be done  
  
### 8.1 Owner jobs  
  
- When customers search for a product or service like mine, show me whether and where they can find my business.  
- When customers compare me with alternatives, show me where competitors are stronger and where I can differentiate.  
- When prospective customers visit my website, show me where they may become confused or abandon the journey.  
- When customers try to answer a question themselves, show me whether the answer is findable, complete, clear, and trustworthy.  
- When someone contacts my business, tell me whether they receive a timely and useful response.  
- When customer questions or competitor behavior changes, summarize what changed and what deserves action.  
- When a problem is identified, teach me how to solve it with AI tools or offer a suitable done-with-me or managed fix.  
- When my team changes a website or process, let me retest it without conducting a manual mystery shop.  
- When performance deteriorates, alert me before customers complain or revenue is lost.  
- When a problem is identified, show me the smallest practical fix and its expected benefit.  
  
### 8.2 Prospect jobs  
  
- Let me verify my relationship to the business without a lengthy manual onboarding process.  
- Let me receive a useful four-area Overview and choose one free Deep Dive before I commit to a purchase or sales call.  
- Let me understand how the analysis was produced and inspect the evidence.  
- Let me add one or multiple Deep Dives as one-off or scheduled reports without repeating business setup.  
- Let me separately authorize active testing without confusing domain verification with test consent.  
  
### 8.3 Internal operator jobs  
  
- Let me generate high-quality personalized audits without manually reviewing every website.  
- Route uncertain, failed, or potentially unsafe tests to a review queue.  
- Show me model costs, test failures, consent state, and recommendation performance.  
- Let me update audit rules and scoring without redeploying the entire product.  
  
---  
  
## 9. Value proposition and positioning  
  
### 9.1 Core proposition  
  
> See your business through a customer's eyes. Learn whether customers can find you, choose you, get started, help themselves, and receive a useful response—and what to improve first.  
  
### 9.2 Positioning principles  
  
- Sell visibility and improvement, not “AI.”  
- Lead with evidence rather than generic best practices.  
- Present prioritized actions rather than a large analytics dashboard.  
- Make initial value available before integrations or configuration.  
- Explain findings in commercial and customer terms.  
- Distinguish clearly between observed facts, model interpretations, and estimated impact.  
  
### 9.3 Differentiation hypothesis  
  
The product combines categories that are often separate:  
  
1. Search and AI discoverability analysis.  
2. Website, conversion, and competitor-journey analysis.  
3. Self-service content and customer-question coverage.  
4. Synthetic customer-journey or mystery-shopper testing.  
5. Direct paths from a diagnosed problem to monitoring, personalized learning, assisted fixes, or automation.  
  
The defensible value should come from reliable evidence collection, vertical-specific journey playbooks, transparent scoring, longitudinal benchmarks, and a continuously improving connection between findings and effective fixes—not from generic LLM-generated advice.  
  
### 9.4 Product portfolio and packaging  
  
| Product area | Primary customer question | Representative output | Standalone value |  
| --- | --- | --- | --- |  
| Discoverability Inspector | Can new customers find us? | Indexability, sampled search visibility, search-intent gaps, AI-discovery observations, and competitors receiving visibility. | Identifies why relevant demand may not reach the site. |  
| Conversion Inspector | Can customers understand, choose, and start? | Equivalent customer scenarios across the business and competitors, friction evidence, strengths, weaknesses, and prioritized improvements. | Identifies where prospective customers may choose an alternative or abandon. |  
| Self-Service Inspector | Can customers find the help they need? | Question library, answer coverage, findability and quality grades, competitor comparison, and missing-content plan. | Reduces unanswered questions and avoidable contacts while improving trust. |  
| Response Inspector | What happens when customers contact us? | Authorized synthetic inquiry, acknowledgement and response timing, answer quality, next-step clarity, and follow-up behavior. | Measures the customer experience after the website journey ends. |  
  
Business Inspector must support two report depths:  
  
1. **Business Inspector Overview:** a free high-level assessment across all four product areas for a verified business, intended for orientation and opportunity prioritization.  
2. **Inspector Deep Dive:** an evidence-rich analysis of one selected product area, intended to produce specific and actionable improvements. The first Deep Dive is complimentary for each verified business; additional Deep Dives are paid.  
  
An Overview must not imply the evidence depth or certainty of a Deep Dive. After receiving the Overview, the customer should be able to choose the area for its complimentary Deep Dive and later add one or multiple paid areas without repeating business onboarding. A paid Deep Dive may be delivered once or on a supported recurring cadence. Multi-area recurring packages should reuse evidence and avoid charging for duplicated collection work.  
  
The complimentary Deep Dive entitlement belongs to the verified business, not to each user account, email address, subdomain, or repeated verification attempt. The entitlement policy must define how related domains, locations, franchises, ownership changes, and legitimate requalification are handled.  
  
### 9.5 Cross-product recurring offerings  
  
Three offerings extend one or more inspectors after the initial diagnosis:  
  
#### A. Improvement Monitor  
  
A weekly or monthly report that explains:  
  
- what changed on the customer's site or journey;  
- which previous findings improved, regressed, or remain unresolved;  
- material changes in relevant competitor experiences;  
- sampled discoverability or answer-coverage movement;  
- newly detected customer questions or topic clusters;  
- external changes that may affect the customer, with source and confidence;  
- the three most valuable next actions.  
  
The report must be delta-first. It should not regenerate a long static audit when little has changed.  
  
#### B. Personalized AI Improvement Course  
  
A tailored, task-oriented learning path generated from verified customer findings and a maintained base curriculum for tools such as Codex, Claude, and other suitable AI workflow tools. The course should teach the customer how to address its own issues using examples, source material, and constraints from its business.  
  
Each personalized course must include:  
  
- the business outcome and verified finding it addresses;  
- prerequisite skill and access assumptions;  
- a small sequence of practical lessons;  
- customer-specific examples and reusable instructions, skills, or workflow patterns;  
- approval, security, privacy, and quality-control guidance;  
- a concrete deliverable, such as an improved FAQ, landing-page draft, or response workflow;  
- a Business Inspector retest that verifies whether the outcome improved.  
  
This is not an automatically generated generic prompt library. Customer-specific content must be grounded in verified findings, while tool instruction comes from a maintained and versioned base course.  
  
#### C. Customer Question Pulse  
  
A weekly self-service intelligence update based on publicly available questions and discussions from approved social, community, review, search, and competitor sources. Candidate sources include Reddit, X, relevant industry forums, review platforms, and public Q&A surfaces where access and use are permitted. It may include questions directly about the customer's product or service and category-level questions involving competitors or similar offerings.  
  
The update should:  
  
- collect only from approved sources and methods;  
- deduplicate and cluster semantically similar questions;  
- distinguish direct-brand, competitor, and category-level questions;  
- identify emerging, persistent, and declining themes;  
- compare the questions with the customer's current public answers;  
- recommend new or revised FAQ, help, product, service, and comparison content;  
- generate review-ready drafts when requested;  
- feed new high-value questions into future Self-Service Inspector runs.  
  
Customer Question Pulse is a natural recurring extension of Self-Service Inspector but may also inform Discoverability and Conversion recommendations.  
  
### 9.6 Resolution model  
  
Every verified finding should offer one or more transparent resolution paths:  
  
| Resolution path | Customer promise |  
| --- | --- |  
| Independent action plan | Explain the smallest credible fix, without requiring another Business Inspector purchase. |  
| Personalized learning | Teach the customer how to implement the fix using an appropriate AI-assisted workflow. |  
| Ready-to-approve asset | Provide a draft, content update, checklist, or configuration for customer review. |  
| Assisted or managed fix | Implement a bounded, productized change through an approved integration or service. |  
| Partner referral | Route needs outside Business Inspector's product scope to an appropriate specialist. |  
| Retest and verification | Measure whether the change resolved the finding and record the result. |  
  
The system must never imply that Business Inspector is the only way to resolve a finding. Recommendations should prioritize customer outcome, fit, risk, and effort before provider revenue.  
  
---  
  
## 10. Product principles  
  
1. **Diagnose before selling.** Recommendations must follow observed evidence.  
2. **Read-only before active.** Public scans do not submit forms or contact employees.  
3. **Consent before interaction.** Active inquiries require verified organizational authorization.  
4. **Evidence before scores.** Every material finding links to a screenshot, timestamp, page element, message, or other captured evidence.  
5. **Rules control actions.** Browser and messaging actions operate within deterministic policies and limits; the LLM cannot invent permissions.  
6. **AI interprets; software measures.** Deterministic systems capture timing and state. Models interpret meaning, clarity, tone, and relevance.  
7. **No scareware.** A healthy journey may receive a good result and no sales recommendation.  
8. **One next best action.** Reports emphasize the most valuable few improvements.  
9. **Minimal customer effort.** A URL plus a proportionate business-verification step should be enough to begin.  
10. **Human review for uncertainty.** High-impact or low-confidence findings must be reviewable before delivery.  
11. **Build one inspector at a time.** Shared architecture must not become a reason to require all four products before launch.  
12. **Changes over snapshots.** Recurring reports prioritize meaningful deltas, not repeated static advice.  
13. **Teach, assist, or do.** Customers can choose the level of help appropriate to their skills, time, and risk.  
14. **Verify the outcome.** A completed task is not considered an improvement until the relevant journey is retested where practical.  
15. **Verify before reporting.** Customer-requested reports and free entitlements are available only to verified owners or authorized representatives.  
16. **Separate authority from consent.** Business verification permits report access; it does not permit active interactions, production changes, or recurring charges.  
17. **Earn expansion.** The free Overview and complimentary Deep Dive must be genuinely useful before the product recommends paid areas or recurring schedules.  
  
---  
  
## 11. End-to-end product experience  
  
### Stage A: Request and eligibility check  
  
The requester enters the business domain and basic business identity. Before verification, the system may validate URL syntax, domain reachability, supported geography, supported business type, and whether the business already has an account. It must not generate or reveal a report, consume a complimentary Deep Dive, or permit active testing.  
  
The product explains that the free offer includes:  
  
- one Business Inspector Overview across all four areas;  
- one complimentary Deep Dive in one available area selected by the verified business;  
- optional paid Deep Dives in one or multiple areas, delivered once or on a recurring schedule.  
  
### Stage B: Business authority verification  
  
The requester verifies that it owns, operates, or is authorized to represent the business. Supported methods may include:  
  
- a verification link sent to an email address on the business domain;  
- a DNS TXT record;  
- a temporary HTML file or meta tag on the website;  
- an approved connection to a business-controlled profile or platform;  
- manual review of suitable business-authority evidence when automated methods are not practical.  
  
Verification must bind the user, business entity, domain or approved domain group, method, timestamp, and verification state. The system must support expiration, reverification, ownership changes, disputes, and revocation. Agencies and consultants must demonstrate authority for each client unless a later agency-specific delegation model is supported.  
  
Business verification grants access to reports and free entitlements. It does not authorize form submission, email, account creation, content publication, production changes, or payment.  
  
### Stage C: Free verified outside-in Overview  
  
After verification, the system visits a bounded set of publicly available pages, identifies the business type and relevant customer journeys, and performs high-level checks across Discoverability, Conversion, Self-Service, and Response. The Response portion of the Overview is limited to publicly observable contact-path readiness; it must not claim to measure actual response behavior until an active test is separately authorized.  
  
The scan must not submit forms, send messages, create bookings, log in, bypass access controls, or access non-public information.  
  
The free Business Inspector Overview contains:  
  
- A concise overall assessment with evidence coverage.  
- A high-level result for each of the four areas.  
- The strongest positive observations.  
- The most important actionable opportunities.  
- Representative evidence for each material finding.  
- A clear explanation of likely customer impact.  
- Confidence and limitations.  
- A recommendation for which area would benefit most from a Deep Dive.  
  
### Stage D: Complimentary Deep Dive selection  
  
The verified business chooses one available inspection area for its one-time complimentary Deep Dive. Before confirmation, the product explains the evidence depth, included sources, limits, expected delivery time, and whether the selected area includes an optional active test requiring separate authorization.  
  
The system records the entitlement grant and redemption against the verified business. Changing the selected area after work has started requires an explicit policy so free computation or data costs cannot be repeatedly consumed.  
  
### Stage E: Paid inspection selection  
  
After or alongside the complimentary Deep Dive, the customer may purchase:  
  
- one additional Deep Dive as a one-off report;  
- multiple one-off Deep Dives;  
- a recurring Deep Dive for one area;  
- a recurring multi-area package.  
  
Supported cadences may include weekly, every two weeks, monthly, or a later product-defined schedule appropriate to the area. Pricing, included evidence depth, usage limits, renewal terms, and cancellation behavior must be shown before purchase. A recurring report must focus on change since the prior comparable baseline rather than charging for a duplicated static report.  
  
### Stage F: Separate authorization for synthetic journey tests  
  
If Response Inspector or another area requires an active interaction, the verified representative explicitly authorizes the selected test scenario, permitted channels, prohibited actions, testing hours and frequency, test-recipient rules, observation period, data retention, and notification preferences. The authorization state is distinct from business verification and billing entitlement.  
  
### Stage G: Authorized synthetic journey test  
  
For Response Inspector, the customer selects or approves a test scenario. Its MVP supports one email or website-form inquiry. The system uses a controlled synthetic identity and realistic but non-deceptive test data.  
  
It captures:  
  
- Test start and submission time.  
- Form or email content.  
- Immediate confirmation behavior.  
- Delivery and technical errors.  
- First automated acknowledgement.  
- First meaningful response.  
- Response content and channel.  
- Whether a clear next step is provided.  
- Any later follow-up during the approved observation window.  
  
The system must prevent purchases, payments, appointment consumption, and other actions outside the approved scenario.  
  
### Stage H: Results and recommendations  
  
The report combines public-journey findings with active-test evidence. It separates:  
  
- What was directly observed.  
- What was measured.  
- What the model inferred.  
- What remains unknown.  
- Which actions are recommended.  
  
Recommendations link to one of three outcomes:  
  
1. Customer can fix it independently.  
2. Customer can learn how to fix it through a personalized AI improvement course.  
3. Customer can approve a ready-made asset, activate an appropriate paid product or service, or use a partner.  
  
All supported paths should lead to retesting after the change.  
  
### Stage I: Recurring improvement  
  
The business can schedule a weekly or monthly Improvement Monitor for selected inspection areas. The system compares results over time and reports only material changes, including customer-site improvements or regressions, competitor changes, discoverability movement, emerging public questions, answer-coverage gaps, broken forms, missing acknowledgements, slower responses, or lower-quality answers.  
  
### Stage J: Learning, assisted fixes, and verification  
  
The customer chooses how much help it wants. Business Inspector can produce an independent action plan, personalize a learning course from its maintained AI curriculum, prepare an asset for approval, activate a bounded managed solution, or refer the work. Once a change is made, the relevant inspector reruns the affected checks and records whether the evidence improved.  
  
---  
  
## 12. Audit model  
  
### 12.1 Shared business and competitor context  
  
Before scoring any inspector, the system should establish a reusable context containing:  
  
- business identity, locations, products, services, audience, and stated differentiators;  
- primary customer intents and journey types;  
- supported geography and language;  
- known public channels and business-controlled sources;  
- candidate competitors and the reason each is relevant;  
- inspection date, source availability, and material limitations.  
  
Competitors may be suggested by search results, category and location similarity, customer-provided input, and public market context. The customer must be able to correct the selection. Comparisons must distinguish direct competitors from marketplaces, directories, informational sites, and non-equivalent alternatives.  
  
### 12.2 Discoverability Inspector  
  
| Dimension | Example checks |  
| --- | --- |  
| Technical indexability | Robots directives, sitemap presence, canonicals, response status, crawlable navigation, and indexability signals. |  
| Search-intent coverage | Whether the site contains useful pages for representative branded, non-branded, product/service, problem, and location intents. |  
| Sampled search visibility | Whether and where the business appears for a disclosed sample of realistic searches, subject to geography and personalization limitations. |  
| Local discovery | Business identity consistency, relevant local pages and signals, and visibility for service-plus-location needs where applicable. |  
| AI-assisted discovery | Whether sampled AI answer experiences identify or recommend the business, with provider, prompt, date, and non-determinism disclosed. |  
| Competitive visibility | Which relevant competitors appear instead and the content or signals plausibly associated with that visibility. |  
| Opportunity gaps | Missing topics, pages, structured information, comparisons, proof, or location coverage. |  
  
The product must distinguish technical indexability, sampled visibility, and inferred opportunity. It must not present a small query sample as complete market demand or guarantee ranking improvements.  
  
### 12.3 Conversion Inspector  
  
| Dimension | Example checks |  
| --- | --- |  
| Offer clarity | Business purpose, target customer, products/services, geography, pricing expectations, differentiation. |  
| Relevant-path findability | Whether a customer can locate the right product, service, plan, quote, booking, signup, trial, or purchase path. |  
| Decision support | Pricing transparency, proof, comparisons, policies, risk reduction, and expectations. |  
| Trust | Contact details, reviews, credentials, policies, team or business identity, and consistency. |  
| Journey friction | Steps, required fields, account requirements, unclear choices, errors, distractions, and next-step clarity. |  
| Mobile experience | Readability, navigation, tap targets, form usability, intrusive elements, and performance indicators. |  
| Accessibility basics | Labels, contrast indicators, keyboard path where testable, text alternatives, and error clarity. |  
| Competitor comparison | Equivalent scenario outcomes, relative strengths, weak spots, quick wins, and opportunities to adapt or differentiate. |  
  
The inspector should run a common set of customer scenarios against the target and selected competitors, stopping before consequential actions such as purchase, payment, account creation, appointment consumption, or form submission unless separately authorized. Recommendations should explain what to preserve, adapt, avoid, or use as a differentiation opportunity—not simply tell the customer to copy a competitor.  
  
### 12.4 Self-Service Inspector  
  
The system should build a versioned library of representative customer questions using applicable sources such as:  
  
- the business's public products, services, help content, policies, and customer-provided sources;  
- relevant competitor and category content;  
- approved public search, review, social, forum, and community sources;  
- vertical-specific question templates;  
- questions explicitly supplied or approved by the customer.  
  
Each question should be categorized by customer journey stage, topic, audience, risk, frequency signal, commercial importance, and source. The inspector then evaluates:  
  
| Dimension | Question answered |  
| --- | --- |  
| Coverage | Does a relevant answer exist? |  
| Findability | Can a normal customer reasonably locate it from the site or search path? |  
| Completeness | Does it answer the full question and important follow-ups? |  
| Clarity | Is it understandable to the intended customer? |  
| Consistency | Do relevant pages provide compatible information? |  
| Freshness | Is the answer current enough for the subject and inspection date? |  
| Trust | Is it specific, credible, supported, and appropriately qualified? |  
| Actionability | Does the customer know what to do next? |  
| Competitive coverage | Do relevant competitors answer the need more effectively or leave a differentiation gap? |  
  
Questions must be weighted. A rare but high-consequence question may deserve higher priority than a common low-impact question. The report must disclose which question set was tested and avoid claiming complete coverage of all customer needs.  
  
### 12.5 Response Inspector  
  
| Dimension | Example measures |  
| --- | --- |  
| Submission reliability | Successful submission, confirmation, duplicate behavior, and technical error. |  
| Acknowledgement | Whether acknowledgement occurs and elapsed time. |  
| Meaningful response | Whether a human or useful automated answer arrives and elapsed time. |  
| Relevance | Whether the response addresses the actual questions. |  
| Accuracy | Whether the response is consistent with approved or public business information. |  
| Clarity | Understandability, structure, and absence of unnecessary jargon. |  
| Tone and trust | Professionalism, empathy where appropriate, and confidence without overclaiming. |  
| Conversion guidance | Clear next action, booking or quote path, requested information, and ownership. |  
| Follow-up | Whether appropriate follow-up occurs within the approved observation window. |  
| Channel continuity | Whether the customer must repeat information or receives contradictory messages. |  
  
### 12.6 Scenario model  
  
Each comparison or active test scenario must define:  
  
- Business vertical and service type.  
- Customer intent.  
- Questions to ask.  
- Synthetic profile and safe test data.  
- Public pages, search context, or approved active channel.  
- Start time and observation period.  
- Actions explicitly permitted.  
- Actions explicitly forbidden.  
- Expected response elements.  
- Scoring rubric.  
- Stop conditions.  
  
Initial scenarios should be simple, common, and low-impact, such as finding a relevant service, understanding a general price range, locating a policy answer, determining required preparation, or identifying the correct next step for a quote. Active scenarios can ask these questions only after authorization.  
  
### 12.7 Recurring change model  
  
Every scheduled report should compare the current evidence with a stable prior baseline and classify changes as:  
  
- customer improvement;  
- customer regression;  
- competitor or market movement;  
- newly observed external change;  
- emerging customer-question theme;  
- scoring or methodology change;  
- source unavailable or uncertain.  
  
The report must not describe a methodology change as a real-world performance change. External changes require a dated source, relevance explanation, and confidence level.  
  
---  
  
## 13. Scoring and evidence requirements  
  
### 13.1 Scoring principles  
  
- Scores summarize evidence; they do not replace it.  
- Each inspector receives its own score and evidence coverage. An overall score, if shown, must not conceal a weak area or mix incomparable evidence depths.  
- Each dimension receives a score, confidence level, and evidence coverage indicator.  
- Not-applicable checks must not reduce a score.  
- Missing evidence must be represented as unknown rather than assumed failure.  
- Critical findings require stronger evidence or human review.  
- Scoring weights may vary by vertical but must be versioned and disclosed at a useful level.  
- Historical reports retain the scoring version used at the time.  
  
### 13.2 Finding structure  
  
Every finding must contain:  
  
- Finding title.  
- Category and severity.  
- Observed evidence.  
- Source URL, journey step, or message reference.  
- Source type and collection method, including query, location, platform, or question-set context where relevant.  
- Timestamp when relevant.  
- Deterministic measurement when available.  
- Model interpretation.  
- Confidence level.  
- Likely customer or commercial impact.  
- Recommended action.  
- Whether the provider sells a relevant solution.  
  
### 13.3 Suggested severity model  
  
| Severity | Meaning |  
| --- | --- |  
| Critical | Journey cannot be completed, inquiry is lost, or the behavior creates significant customer harm or risk. |  
| High | Likely to cause material abandonment, misunderstanding, or lost opportunity. |  
| Medium | Creates friction or weakens trust but does not block the journey. |  
| Low | Improvement opportunity with limited immediate impact. |  
| Positive | Effective behavior worth preserving. |  
  
### 13.4 Report integrity  
  
The commercial recommendation engine must not influence the underlying audit result. A separate mapping layer may connect a verified finding to an available product, but the audit must first be completed independently.  
  
---  
  
## 14. Core functional requirements  
  
Priority definitions:  
  
- **P0:** Required for the shared platform or the first selected inspector MVP.  
- **P0-I:** Required only when its associated inspector is the selected release; these requirements are mutually conditional rather than cumulative.  
- **P1:** Important after the core journey works reliably.  
- **P2:** Later expansion.  
  
The first release includes shared P0 requirements plus the P0-I requirements for one selected inspector. It does not include every P0-I requirement across all four inspectors.  
  
| ID | Requirement | Priority |  
| --- | --- | --- |  
| FR-001 | Accept and normalize a public business website URL for eligibility checking without generating or revealing a report before verification. | P0 |  
| FR-002 | Crawl a bounded set of public pages while respecting configured limits and exclusions. | P0 |  
| FR-003 | Identify likely business type, services, location, contact paths, and primary calls to action. | P0 |  
| FR-004 | Render and inspect the journey in a real browser at desktop and mobile viewport sizes. | P0 |  
| FR-005 | Capture screenshots, relevant page content, URLs, and timestamps as report evidence. | P0 |  
| FR-006 | Detect forms, email links, booking links, telephone links, and social contact paths without activating them. | P0 |  
| FR-007 | Evaluate the public journey against a versioned vertical-specific rubric. | P0 |  
| FR-008 | Produce an authenticated report experience that is available only to verified business representatives and explicitly authorized collaborators. | P0 |  
| FR-009 | Verify that a requester owns, operates, or is authorized to represent the business before generating or revealing a customer-requested report. | P0 |  
| FR-010 | Record explicit consent, permitted channels, test constraints, and revocation state. | P0-I |  
| FR-011 | Let the verified customer approve one test scenario before execution. | P0-I |  
| FR-012 | Submit one controlled inquiry through email or an approved website form. | P0-I |  
| FR-013 | Capture submission confirmation and delivery or execution failure. | P0-I |  
| FR-014 | Receive and correlate acknowledgements and later email responses to the correct test. | P0-I |  
| FR-015 | Measure submission-to-acknowledgement and submission-to-meaningful-response time. | P0-I |  
| FR-016 | Evaluate response relevance, clarity, accuracy, tone, next-step guidance, and follow-up. | P0-I |  
| FR-017 | Produce a combined public and active-test report with evidence and confidence. | P0-I |  
| FR-018 | Map verified findings to independent fixes and available paid solutions without altering audit scores. | P0 |  
| FR-019 | Support manual review, correction, suppression, and approval of uncertain findings. | P0 |  
| FR-020 | Provide an internal view of scan/test state, failures, costs, consent, and manual-review needs. | P0 |  
| FR-021 | Schedule a monthly retest of an approved scenario. | P1 |  
| FR-022 | Compare current results with historical results and highlight material changes. | P1 |  
| FR-023 | Notify the customer of broken journeys or significant degradation. | P1 |  
| FR-024 | Let customers mark findings as fixed, irrelevant, or planned and request a retest. | P1 |  
| FR-025 | Support business profile corrections and approved source information. | P1 |  
| FR-026 | Support billing and entitlements for one-off Deep Dives, recurring inspections, multi-area packages, monitoring, and optional automation. | P1 |  
| FR-027 | Benchmark results against anonymized, sufficiently large vertical cohorts. | P2 |  
| FR-028 | Support agencies and multiple client businesses. | P2 |  
| FR-029 | Support voice, SMS, social messaging, and booking journeys. | P2 |  
| FR-030 | Support multiple locations, languages, and countries. | P2 |  
| FR-031 | Inspect technical indexability signals, including crawl directives, sitemap, canonicals, response status, and internal discovery paths. | P0-I |  
| FR-032 | Generate and allow review of a representative set of branded, non-branded, service/product, problem, and location search intents. | P0-I |  
| FR-033 | Sample conventional and, where supported, AI-assisted discovery results with query, provider, date, geography, and limitations recorded. | P0-I |  
| FR-034 | Identify candidate competitors and record the evidence and rationale for relevance; let the customer correct the set. | P0 |  
| FR-035 | Run equivalent read-only customer scenarios across the target and selected competitor sites. | P0-I |  
| FR-036 | Compare journey steps, clarity, trust, proof, friction, answer coverage, and differentiation opportunities without assuming competitor behavior is best practice. | P0-I |  
| FR-037 | Build a versioned customer-question library from the business, competitors, vertical templates, customer input, and approved public sources. | P0-I |  
| FR-038 | Evaluate each selected question for coverage, findability, completeness, clarity, consistency, freshness, trust, and actionability. | P0-I |  
| FR-039 | Weight question gaps by frequency signal, journey stage, customer impact, risk, and commercial importance. | P0-I |  
| FR-040 | Produce a free Business Inspector Overview for a verified business that summarizes all four areas while disclosing reduced depth and evidence coverage. | P0 |  
| FR-041 | Produce an Inspector Deep Dive for one selected product area using its versioned rubric and evidence requirements. | P0 |  
| FR-042 | Deliver a weekly or monthly delta-first Improvement Monitor for the customer's selected inspection areas. | P1 |  
| FR-043 | Detect and classify customer-site improvements, regressions, unresolved findings, competitor changes, external changes, and methodology changes. | P1 |  
| FR-044 | Associate external-change claims with dated sources, relevance, confidence, and affected findings. | P1 |  
| FR-045 | Map a verified finding to suitable independent, learning, ready-to-approve, managed, partner, and retest resolution paths. | P0 |  
| FR-046 | Generate a personalized AI improvement course from verified customer findings and a maintained, versioned base curriculum. | P1 |  
| FR-047 | Include customer-specific objectives, examples, practical steps, safety constraints, deliverables, and retest criteria in each course. | P1 |  
| FR-048 | Record the base curriculum version, tool assumptions, generated adaptations, customer approval, and completion state. | P1 |  
| FR-049 | Collect customer questions from approved public social, community, review, search, and competitor sources without posting or contacting users. | P1 |  
| FR-050 | Deduplicate and cluster questions and label them as direct-brand, competitor, or category-level. | P1 |  
| FR-051 | Identify emerging, persistent, and declining question themes and compare them with current website answer coverage. | P1 |  
| FR-052 | Produce a weekly Customer Question Pulse with prioritized content gaps and optional review-ready drafts. | P1 |  
| FR-053 | Let customers approve, reject, edit, export, or mark as implemented any generated course, asset, or content recommendation. | P1 |  
| FR-054 | Retest implemented changes and link new evidence to the originating finding and resolution path. | P0 |  
| FR-055 | Support one or more approved business-authority verification methods and record the user, business entity, domain or domain group, method, timestamp, status, and evidence reference. | P0 |  
| FR-056 | Support verification expiration, reverification, revocation, ownership disputes, and a manual-review fallback without silently granting access. | P0 |  
| FR-057 | Prevent unverified users from generating, viewing, sharing, or redeeming reports and free benefits for arbitrary third-party domains. | P0 |  
| FR-058 | Grant and track one complimentary Deep Dive entitlement per verified business, with controls for duplicate accounts, related domains, repeated verification, and partial redemptions. | P0 |  
| FR-059 | Let the verified customer select the complimentary Deep Dive area from the Deep Dive products currently available. | P0 |  
| FR-060 | Let a customer purchase one or multiple additional Deep Dives as one-off reports or recurring inspections. | P1 |  
| FR-061 | Support product-defined weekly, two-week, monthly, and other approved recurring cadences without implying that every area benefits from every cadence. | P1 |  
| FR-062 | Show price, included areas, inspection depth, usage limits, renewal terms, next run, cancellation state, and entitlements before purchase and in the customer workspace. | P1 |  
| FR-063 | Preserve comparable baselines and history across free, one-off, and recurring reports so customers do not repeat onboarding or pay for duplicated collection work. | P1 |  
| FR-064 | Maintain separate states for business verification, report entitlement, active-test consent, and production-change authorization. | P0 |  
| FR-065 | Run a bounded high-level check set for each of the four Overview areas without requiring the full Deep Dive requirement set for all four areas. | P0 |  
  
---  
  
## 15. Report and interface requirements  
  
### 15.1 Pre-verification and access experience  
  
Before verification, the interface may show only:  
  
1. Entered business identity and domain.  
2. Eligibility or unsupported-business status.  
3. Available verification methods.  
4. A plain-language explanation of the free Overview and complimentary Deep Dive.  
5. Privacy, authorization, and active-testing boundaries.  
  
It must not show findings, scores, screenshots, competitor analysis, question libraries, or report excerpts for the requested business. A report may be shared only through authenticated access or an explicitly authorized, revocable share link controlled by the verified business.  
  
### 15.2 Overview and deep-dive reports  
  
The **Business Inspector Overview** must provide:  
  
- confirmation that the report belongs to a verified business workspace;  
- one concise section for each available inspector area;  
- area-specific evidence coverage and confidence;  
- the most important positive and negative finding per area;  
- a clear indication of checks not run or supported;  
- a recommendation for the highest-value deep inspection.  
- a clear choice of which available area to use for the complimentary Deep Dive.  
  
An **Inspector Deep Dive** must provide:  
  
- the selected customer questions, search intents, competitors, or scenarios;  
- reproducible evidence and area-specific scoring;  
- strengths to preserve;  
- gaps, competitor advantages, competitor weak spots, and customer-specific opportunities;  
- prioritized quick wins and longer-term improvements;  
- available resolution paths and retest criteria.  
- whether the report used the complimentary entitlement, was purchased once, or belongs to a recurring plan.  
  
### 15.3 Claimed workspace  
  
The first authenticated experience should prioritize progression rather than configuration:  
  
- Current journey status.  
- Most important finding.  
- Evidence.  
- Recommended next action.  
- Test authorization and controls.  
- Test timeline and results.  
- Retest or activate-fix action.  
- Improvement history across completed inspections.  
- Optional course, asset, and Customer Question Pulse approvals.  
- Remaining complimentary entitlement, purchased areas, recurring cadences, next scheduled reports, and cancellation controls.  
  
It should avoid dense charts, unexplained scores, complex workflow builders, and extensive setup.  
  
### 15.4 Recurring report  
  
The weekly or monthly report must begin with “What changed?” and show:  
  
- confirmed improvements;  
- regressions or new failures;  
- meaningful competitor or external changes;  
- newly important customer questions;  
- unresolved high-priority findings;  
- recommended next actions, each with expected effort and resolution options.  
  
If there is no material change, the report should say so concisely rather than manufacture recommendations.  
  
### 15.5 Personalized course experience  
  
The course should be a short, editable, customer-specific work plan rather than a generic long-form course. It must show the originating finding, intended deliverable, lesson sequence, estimated effort, required tools or access, approval points, and final Business Inspector retest. Customers must be able to remove business details or decline AI-tool personalization.  
  
### 15.6 Plain-language communication  
  
Every report should answer:  
  
- What happened?  
- Where did it happen?  
- How do we know?  
- Why could it matter?  
- How confident are we?  
- What is the smallest useful next step?  
  
---  
  
## 16. AI and automation product requirements  
  
This section defines product behavior, not the final technical architecture.  
  
### 16.1 Deterministic responsibilities  
  
Conventional software or controlled browser automation must handle:  
  
- Navigation and URL boundaries.  
- Timing.  
- Screenshots and evidence capture.  
- Form-field identification and validation where possible.  
- Permission checks.  
- Submission limits.  
- Message correlation.  
- Scheduling.  
- Stop conditions.  
- Audit logs.  
- Billing and entitlements.  
  
### 16.2 Model responsibilities  
  
LLMs or other models may handle:  
  
- Business and service understanding.  
- Customer-journey classification.  
- Likely customer-question generation.  
- Page and offer clarity assessment.  
- Response relevance and quality assessment.  
- Finding summarization.  
- Recommendation drafting.  
- Report personalization.  
- Customer-question clustering and theme labeling.  
- Mapping findings to relevant maintained curriculum modules.  
- Adapting examples, exercises, and draft assets to the customer's verified context.  
  
### 16.3 Model constraints  
  
- Model output must conform to versioned structured schemas.  
- Models cannot authorize actions, expand crawl scope, or change test permissions.  
- Claims must be traceable to captured evidence or labeled as inference.  
- Low-confidence or contradictory results must be routed for review or omitted.  
- Model and prompt versions must be recorded for reproducibility and evaluation.  
- The design should avoid unnecessary dependence on a single model provider.  
- Generated learning content must identify the base curriculum version and must not invent tool capabilities, permissions, or security guarantees.  
- Social-question summaries must preserve uncertainty and must not treat engagement volume as a representative customer survey.  
  
---  
  
## 17. Safety, ethics, privacy, and compliance requirements  
  
### 17.1 Public scans  
  
- Access only public information through normal, non-bypassing behavior.  
- Respect configured site exclusions, rate limits, and applicable platform conditions.  
- Avoid collecting unnecessary personal information.  
- Do not expose personal contact information in customer reports beyond what is necessary and already intentionally public.  
- Do not expose report findings to unverified requesters even when all source material is public.  
- Provide a clear removal, dispute, and opt-out mechanism for future scanning and provider-initiated prospect research.  
  
### 17.2 Business verification and report access  
  
- Require successful business-authority verification before generating or revealing a customer-requested Overview or Deep Dive.  
- Treat same-domain email as one verification signal, not universally sufficient proof where the domain is shared, delegated, parked, or controlled by a third party.  
- Scope access to the verified business entity and approved domains; do not silently extend it to unrelated parent, subsidiary, franchise, client, or marketplace businesses.  
- Record verification state and support expiration, reverification, revocation, disputes, and ownership changes.  
- Protect authenticated reports and customer-controlled share links from search indexing and unauthorized access.  
- Bind the complimentary Deep Dive to the verified business and apply abuse controls without blocking legitimate ownership changes or multi-location organizations.  
- Keep business verification, active-test consent, billing entitlement, and production-change authorization as separate auditable permissions.  
  
### 17.3 Public social and community intelligence  
  
- Use only approved public sources and collection methods consistent with applicable access conditions.  
- Do not access private groups, authenticated content, or content behind access controls without a separate approved integration and customer authorization.  
- Do not contact, reply to, profile, or score individual users.  
- Minimize collection of usernames and personal details; aggregate questions into themes whenever possible.  
- Avoid reproducing unnecessary verbatim user content in customer reports.  
- Preserve source date and enough provenance to validate a theme without exposing individuals unnecessarily.  
- Give customers source controls and a way to exclude irrelevant communities, competitors, or topics.  
- Clearly label weak or potentially manipulated signals, including suspected spam, coordinated content, or very small samples.  
  
### 17.4 Active tests  
  
- Require verified organizational authorization before the first active test.  
- Record who authorized the test, when, and under which conditions.  
- Allow authorization to be revoked.  
- Use dedicated synthetic identities and clearly controlled test data.  
- Limit volume and frequency.  
- Do not impersonate a real identifiable person.  
- Do not create a purchase, payment, debt, reservation, dispatch, emergency response, or other real-world obligation.  
- Do not test highly sensitive, regulated, or safety-critical scenarios in the MVP.  
- Stop immediately when an interaction leaves the authorized channel or scenario.  
- Provide a mechanism for test records to be identified and removed from operational systems when appropriate.  
  
### 17.5 Personalized learning and generated fixes  
  
- Do not include secrets, personal data, credentials, or proprietary customer content unless the customer explicitly supplies and authorizes it for that purpose.  
- Never instruct an AI tool to publish, send, deploy, purchase, or modify production systems without a clear customer approval step.  
- Separate educational guidance from actions executed by Business Inspector.  
- Explain when tool-specific instructions may have changed and require current validation before consequential use.  
- Make generated assets reviewable and editable before publication or implementation.  
- Do not claim that course completion guarantees the business outcome; verify through a relevant retest where possible.  
  
### 17.6 Commercial integrity  
  
- Separate audit scoring from recommendation and upsell logic.  
- Never invent a failure or exaggerate impact to promote a product.  
- Disclose when an improvement is available from the provider.  
- Allow the customer to export or act on recommendations independently.  
- Clearly distinguish measured facts, public observations, estimates, and model opinions.  
  
### 17.7 Legal review  
  
Before launch in any jurisdiction, obtain appropriate review of web crawling, search-result collection, public social and community monitoring, personal-data processing, electronic outreach, report publication, mystery-shopping authorization, message recording, retention, generated content, and marketing practices. The product must be configurable by market and source rather than assuming one global rule set.  
  
---  
  
## 18. Recommendation and product mapping  
  
The initial product should diagnose broadly within its defined journey but sell narrowly. Potential mapping:  
  
| Verified finding | Independent recommendation | Potential later product |  
| --- | --- | --- |  
| Important pages are not indexable | Correct crawl, canonical, sitemap, or internal-linking configuration. | Discoverability technical fix. |  
| Relevant search intent lacks useful content | Create a focused page or improve an existing one around the actual customer need. | Search-intent content package. |  
| Competitor is easier to understand or trust | Adapt the relevant pattern while preserving brand and differentiators. | Conversion improvement package. |  
| Unclear or hidden contact path | Simplify page and make the next step explicit. | Conversion improvement package. |  
| Broken or high-friction form | Repair or replace the form and reduce required fields. | Managed smart form. |  
| Important customer questions are unanswered | Add or revise specific FAQ, help, product, service, or policy content. | Self-service content package. |  
| Answer exists but is difficult to find | Improve navigation, internal linking, page structure, and terminology. | Knowledge-architecture improvement. |  
| New recurring questions emerge publicly | Update approved content and monitor the topic. | Customer Question Pulse and content drafts. |  
| No acknowledgement | Send an immediate confirmation with expectations. | Lead acknowledgement automation. |  
| Slow meaningful response | Route and draft inquiries immediately. | AI-assisted lead response. |  
| Incomplete or inaccurate answers | Create an approved business knowledge source. | Knowledge and reply assistant. |  
| No clear next step | Add quote, booking, or callback guidance. | Qualification and booking workflow. |  
| No follow-up | Introduce a bounded follow-up sequence. | Lead follow-up automation. |  
| Poor complaint handling | Detect and escalate negative interactions. | Complaint recovery workflow. |  
| No post-service engagement | Request feedback or reviews and prompt return visits. | Review and retention automation. |  
| Customer wants to implement the change | Follow a tailored, controlled AI-assisted workflow and retest the result. | Personalized AI Improvement Course. |  
  
The first inspector release should implement at most one tightly bounded provider-assisted fix. The selected fix should correspond to that inspector's most frequent, valuable, and safely repeatable finding. Lead acknowledgement and basic follow-up remains the leading hypothesis only if Response Inspector ships first.  
  
---  
  
## 19. Monetization hypotheses  
  
Pricing and packaging require customer discovery and willingness-to-pay testing. Initial hypotheses are:  
  
### 19.1 Acquisition product  
  
- **Verified Business Inspector Overview:** free, with high-level findings and actionable priorities across all four areas.  
- **Complimentary Inspector Deep Dive:** one free Deep Dive in one available area chosen by the verified business.  
  
Both benefits are granted to the verified business rather than to each user account. Verification and entitlement policies must prevent repeated free claims through alternate emails, user accounts, subdomains, or minor domain variations while allowing legitimate ownership changes and multi-location structures.  
  
No report is generated or revealed to an arbitrary unverified requester. Provider-initiated prospect research, if used, follows a separate controlled workflow and does not create a public entitlement or allow third-party access.  
  
### 19.2 Paid Deep Dives  
  
After the complimentary Deep Dive, customers may purchase:  
  
- an additional one-area Deep Dive as a one-off report;  
- several one-off Deep Dives as a bundle;  
- a recurring Deep Dive in one area;  
- a recurring multi-area inspection package.  
  
The supported cadence may be weekly, every two weeks, monthly, or another interval validated for the inspection area. A customer should not be sold a higher-frequency cadence when the underlying evidence is unlikely to change meaningfully at that rate.  
  
Pricing should reflect evidence depth, external-data cost, number of competitors or scenarios, frequency, and customer value while remaining understandable to a nontechnical owner. Exact prices remain a hypothesis for product-definition work.  
  
### 19.3 Recurring improvement product  
  
- Weekly or monthly Improvement Monitor.  
- Historical comparisons and verified-fix tracking.  
- A limited number of approved deep checks or active tests.  
- Competitor and relevant external-change monitoring.  
- Optional Customer Question Pulse.  
  
A plausible initial price range is $49-$149 per month depending on included areas, test frequency, evidence depth, and customer value. This is a hypothesis, not a requirement.  
  
### 19.4 Expansion revenue  
  
- One-area Inspector Deep Dives.  
- Personalized AI Improvement Courses.  
- Review-ready content and conversion assets.  
- Managed website, self-service, or discoverability improvements.  
- Automated acknowledgement and follow-up.  
- Additional channels or scenarios.  
- Additional locations.  
- Agency/client workspaces.  
- One-time managed fixes.  
  
Usage limits or credits may be appropriate if model, browser, messaging, or external-data costs vary materially. Pricing should remain understandable to a nontechnical owner.  
  
### 19.5 Packaging model and pricing hypotheses  
  
| Package | Purpose | Commercial hypothesis |  
| --- | --- | --- |  
| Eligibility check | Confirm that the business and domain can be supported; reveal no findings before verification. | Free. |  
| Business Inspector Overview | High-level orientation and actionable priorities across all four areas. | Free after business verification. |  
| Complimentary Inspector Deep Dive | In-depth analysis of one selected available area. | One per verified business. |  
| One-off Inspector Deep Dive | In-depth analysis of an additional selected area. | One-time paid product, with optional multi-area bundle. |  
| Recurring Inspector Deep Dive | Repeat one or multiple selected areas and report meaningful changes. | Weekly, every two weeks, monthly, or other supported subscription cadence. |  
| Improvement Monitor | Weekly or monthly changes and prioritized actions. | Core recurring subscription. |  
| Customer Question Pulse | Emerging customer questions and content gaps. | Recurring add-on or Self-Service plan feature. |  
| Personalized AI Improvement Course | Teach the customer to implement selected fixes. | Per-finding, bundle, or premium-plan add-on. |  
| Assisted or managed fix | Deliver a bounded improvement. | One-time service or productized recurring module. |  
  
The free Overview and complimentary Deep Dive must be valuable without an ongoing subscription. A paid one-off Deep Dive must also stand alone. The recurring proposition depends on meaningful change detection and improvement tracking, not withholding the initial diagnosis or repeatedly packaging the same static findings.  
  
---  
  
## 20. Go-to-market model  
  
### 20.1 Inbound opt-in  
  
The business enters its website and begins verification. Only after the requester proves an authorized relationship to the business does the system generate or reveal the free Overview and grant the complimentary Deep Dive. This is the cleanest initial path and should be supported first.  
  
### 20.2 Proactive outside-in analysis  
  
The provider may perform read-only public-information research for selected prospects without taking active actions. This capability is restricted to an approved internal prospecting workflow; it must not become a public tool that lets arbitrary users inspect third-party domains. Outreach may invite the business to verify ownership and unlock its free Overview. Detailed findings remain private until verification. Outreach practices must be reviewed and configured for the relevant market.  
  
### 20.3 Partnerships  
  
Potential later channels include:  
  
- Web designers and local marketing agencies.  
- Industry associations.  
- CRM, form, booking, or communications consultants.  
- Franchises and multi-location operators.  
- Small-business communities.  
  
### 20.4 Vertical launch strategy  
  
Launch language should be specific to one business category rather than presenting a generic “AI business audit.” The report, scenarios, benchmarks, recommendations, and examples should use the customer's real operating vocabulary.  
  
### 20.5 Expansion and cross-sell  
  
The primary expansion sequence should be evidence-led:  
  
1. The first inspector establishes a useful business profile and finding history.  
2. The free Overview recommends the most relevant area, while the verified business chooses how to use its complimentary Deep Dive.  
3. The completed Deep Dive recommends another inspector only when an observed gap makes it relevant.  
4. The customer can buy that area once or select a justified recurring cadence.  
5. Improvement Monitor demonstrates continuing change or verifies completed work.  
6. Customers choose independent action, a personalized course, a ready-to-approve asset, or a managed fix.  
7. Results from retesting inform the next recommendation.  
  
This sequence should feel like progressive assistance, not a funnel that manufactures additional problems.  
  
---  
  
## 21. Success metrics  
  
Targets below are initial product hypotheses and must be refined during implementation planning.  
  
### 21.1 Acquisition funnel  
  
- Percentage of requesters who complete business verification.  
- Verification success, abandonment, manual-review, dispute, and false-acceptance rates.  
- Percentage of verified Overview runs successfully completed.  
- Time from successful verification to Overview delivery.  
- Overview open and completion rate.  
- Percentage of verified businesses that redeem the complimentary Deep Dive.  
- Distribution of complimentary Deep Dive area selection versus the system recommendation.  
- Percentage of complimentary Deep Dive customers that purchase an additional one-off area.  
- Percentage that starts a recurring single-area or multi-area plan.  
- Percentage of eligible Response Inspector customers that authorize an active test.  
- Percentage of completed audits that start a paid monitoring or automation product.  
  
### 21.2 Customer value  
  
- Percentage of reports containing at least one customer-confirmed useful finding.  
- Percentage of findings marked fixed, planned, or retested.  
- Number of material journey failures detected before customer complaints.  
- Improvement in response time or response-quality score after fixes.  
- Monthly active monitored businesses.  
- Retention and churn.  
- Percentage of customers who implement at least one recommendation.  
- Percentage of implemented changes that show measurable improvement on retest.  
- Percentage of recurring reports containing a customer-confirmed meaningful change.  
- Reduction in high-priority self-service question gaps.  
- Customer Question Pulse recommendations approved, published, or rejected.  
- Personalized course start, completion, deliverable-production, and successful-retest rates.  
  
### 21.3 Quality and trust  
  
- Human agreement with material model findings.  
- Critical false-positive rate.  
- Percentage of findings with complete evidence.  
- Active-test correlation accuracy where Response Inspector is enabled.  
- Customer disputes or suppressed findings.  
- Opt-out, removal, and consent-revocation completion time.  
  
### 21.4 Operational viability  
  
- Average variable cost per scan, comparison, question set, and active test where applicable.  
- Percentage of runs needing manual intervention.  
- Support time per customer per month.  
- Failed or incomplete test rate.  
- Gross margin by plan.  
- Operator hours required per 100 monitored businesses.  
  
---  
  
## 22. Quality and evaluation plan  
  
### 22.1 Golden journey set  
  
Create a versioned evaluation set of representative websites and approved synthetic responses covering:  
  
- Good and poor offer clarity.  
- Working and broken contact paths.  
- Short and excessive forms.  
- Mobile and desktop differences.  
- Immediate, delayed, irrelevant, incomplete, and strong responses.  
- Automated acknowledgements versus meaningful replies.  
- Appropriate and inappropriate follow-up.  
- Cases where a check is not applicable or evidence is insufficient.  
- Indexed and blocked page examples.  
- Representative and misleading competitor selections.  
- Equivalent and non-equivalent competitor journeys.  
- Answerable, partially answered, contradictory, outdated, and unanswerable customer questions.  
- Stable, emerging, spammed, and low-signal social-question clusters.  
- Correctly and incorrectly personalized learning recommendations.  
  
### 22.2 Human review benchmark  
  
Customer-experience reviewers should independently score the golden set. Model outputs should be compared with the human rubric. Material disagreements must be analyzed before changing prompts, models, or scoring.  
  
### 22.3 Required MVP quality gates  
  
- Customer-requested report findings cannot be generated or accessed before successful business verification.  
- Verification, report entitlement, active-test consent, and production-change authorization are independently enforceable and auditable.  
- The complimentary Deep Dive cannot be repeatedly redeemed through duplicate user accounts or trivial domain variations, subject to a documented exception process.  
- A report can reproduce or display the evidence underlying every high- or critical-severity finding.  
- Timing measurements come from deterministic timestamps, not model estimates.  
- Active tests, where supported, cannot run without valid recorded authorization.  
- Forbidden actions are blocked independently of model output.  
- Failed and partial tests are labeled as such and do not produce fabricated conclusions.  
- Scoring and model versions are traceable for every report.  
- Manual reviewers can correct or suppress findings before customer delivery.  
- Overview reports clearly distinguish high-level coverage from Deep Dive evidence.  
- Recurring reports distinguish real-world changes from source, model, prompt, and scoring changes.  
- Personalized courses remain traceable to verified findings and maintained curriculum modules.  
- Public-question summaries do not expose unnecessary personal information or overstate representativeness.  
  
Exact numerical thresholds should be defined in the implementation specification after the evaluation set exists.  
  
---  
  
## 23. MVP scope and phased delivery  
  
### Phase 0: Concierge validation  
  
Before building the complete product:  
  
- Select one vertical and one geography.  
- Manually conduct 10-20 audits across the four areas using repeatable draft rubrics.  
- Test verification methods and measure how much friction they add to the opt-in funnel.  
- Validate that a free four-area Overview plus one complimentary Deep Dive creates trust and demand for additional paid areas.  
- Compare willingness to pay for additional one-off Deep Dives, multi-area bundles, and recurring inspection cadences.  
- Identify the inspector with the strongest combination of customer value, repeatability, data access, safe operation, and productized fixes.  
- Recruit 5-10 verified businesses for reports and, where applicable, separately authorized active tests.  
- Deliver reports manually or semi-automatically.  
- Validate which findings owners consider credible and valuable.  
- Test whether recurring improvement reports, Customer Question Pulse, personalized learning, or a bounded managed fix is the preferred next purchase.  
- Measure manual effort and model cost.  
  
### Phase 1: Shared foundation and first inspector MVP  
  
- URL submission and eligibility check.  
- Business-authority verification, manual-review fallback, and access control.  
- Bounded public crawl.  
- Browser-based desktop and mobile inspection.  
- Reusable business, competitor, source, question, scenario, evidence, finding, recommendation, and history models.  
- Evidence capture.  
- Versioned vertical and first-inspector rubric.  
- Structured findings.  
- High-level Business Inspector Overview across all four areas.  
- One complimentary Deep Dive entitlement per verified business.  
- One fully implemented Inspector Deep Dive product.  
- Foundations for one-off and recurring Deep Dive entitlements and billing.  
- Internal review queue.  
- Claim call to action.  
- Independent action plan.  
- One tightly bounded provider-assisted fix or ready-to-approve asset.  
- Retest and before/after result.  
  
### Phases 2-4: Additional inspector products  
  
Ship one additional inspector per release cycle, typically three to six months, based on validated demand and shared-platform leverage:  
  
- Discoverability Inspector.  
- Conversion Inspector.  
- Self-Service Inspector.  
- Response Inspector.  
  
Do not treat this list as the required shipping order. Each release must work as a standalone paid product and reuse the common foundation. Response Inspector additionally requires business verification, consent controls, approved scenarios, message or form correlation, timing, response evaluation, and safety stop conditions.  
  
The Business Inspector Overview requires reliable high-level evaluators for all four areas and launches with the initial commercial experience. This does not require all four full Deep Dive products. Each Deep Dive still ships independently as its rubric, evidence sources, evaluation set, and resolution paths reach production quality.  
  
### Recurring releases: improvement and resolution products  
  
These may follow the relevant inspector rather than waiting for all four:  
  
- Weekly or monthly Improvement Monitor.  
- Historical comparison and material-change alerts.  
- Customer Question Pulse after Self-Service Inspector has a reliable question model.  
- Personalized AI Improvement Course after the maintained base curriculum and safe adaptation workflow exist.  
- One productized fix per inspector area, selected from recurring verified findings.  
- Billing, entitlements, and usage limits.  
  
### Post-MVP expansion  
  
- Additional verticals and scenario libraries.  
- SMS, voice, authorized social messaging, and booking journeys.  
- Multi-location comparisons.  
- Anonymized benchmarks.  
- Agency workspace.  
- Approved CMS, help-center, search, analytics, and workflow integrations.  
- Review, complaint-recovery, and customer-reactivation modules.  
  
---  
  
## 24. Key risks and mitigations  
  
| Risk | Impact | Mitigation |  
| --- | --- | --- |  
| Product attempts to ship all four inspectors together | Delayed launch and incoherent value proposition | Build the shared minimum foundation, then ship one inspector per release cycle. |  
| Four-area Overview is mistaken for four full inspectors | Scope expansion or overstated evidence | Use bounded high-level checks, disclose evidence depth, and keep full Deep Dive requirements independent. |  
| Verification creates too much opt-in friction | Low Overview completion | Offer several low-effort verification methods, explain why verification protects the business, and provide a bounded manual fallback. |  
| Unauthorized person passes verification | Confidential report access or active-test abuse | Layer verification signals where risk requires it, scope access carefully, support disputes/revocation, and keep active consent separate. |  
| Users repeatedly claim free Deep Dives | Unsustainable acquisition cost | Bind entitlements to the verified business and domain group, detect duplicates, and provide an exception path for legitimate ownership changes. |  
| Findings feel generic | Low trust and conversion | Require direct evidence, vertical rubrics, concrete wording, and clear uncertainty. |  
| Audit appears designed only to sell | Reputational damage | Separate scoring from recommendation mapping and include positive/no-action outcomes. |  
| False positives or hallucinated claims | Customer harm and loss of trust | Structured evidence, confidence, evals, human review, and suppression controls. |  
| Unauthorized fake leads waste business time | Ethical, legal, and reputational risk | Make proactive scans read-only; require verification and consent for active tests. |  
| Form submissions contaminate CRM data | Operational burden for customer | Use controlled test identities, defined frequency, and cleanup identification. |  
| Website variability breaks automation | High manual intervention | Bound supported journeys and verticals; use deterministic browser evidence and fallbacks. |  
| Variable AI/browser costs erode margin | Poor unit economics | Track per-run cost, limit scope, cache safe public facts, and introduce usage limits if needed. |  
| Existing audit tools compete on generic checks | Weak differentiation | Focus on active response behavior, vertical expertise, monitoring, and closed-loop fixes. |  
| Customers will not pay for monitoring | Low recurring revenue | Validate during concierge phase; offer monitoring only around valuable, changing journeys. |  
| Recurring report repeats static advice | Low engagement and rapid churn | Make reports delta-first and suppress output when no material change exists. |  
| Customers buy a cadence faster than meaningful change occurs | Poor value and churn | Recommend cadence by inspection area and change rate; show why a lower frequency may be more appropriate. |  
| External or competitor changes are misattributed | Misleading recommendations | Preserve dated evidence, separate observation from inference, and distinguish source or methodology changes. |  
| Social questions are noisy, biased, or manipulated | Wrong content priorities and trust loss | Use source controls, clustering, sample disclosure, spam signals, and customer review. |  
| Social data collection violates expectations or source conditions | Legal, platform, and reputational risk | Limit collection to approved public methods, minimize personal data, aggregate themes, and configure by source and market. |  
| Personalized courses become generic or technically outdated | Low value or unsafe implementation | Ground every course in findings and maintained curriculum versions; require review and retest. |  
| Generated fixes create production or brand damage | Customer harm | Require explicit approval, scoped permissions, editable assets, rollback where possible, and post-change verification. |  
| Founder becomes a consultant for every customer | Product cannot scale solo | Standardize scenarios, reject custom integrations, and monitor manual time per account. |  
| Compliance differs by country and channel | Launch delays or exposure | Begin in one market, obtain review, and implement configurable consent and retention controls. |  
  
---  
  
## 25. Dependencies and integration categories  
  
The implementation specification will select technologies. At product level, the MVP depends on capabilities for:  
  
- Safe public web crawling.  
- Search visibility and indexability data appropriate to the selected inspector.  
- Approved public social, community, review, and question-source access where Customer Question Pulse is offered.  
- Real-browser rendering and evidence capture.  
- Structured extraction and model inference.  
- Report generation, authenticated hosting, and customer-controlled revocable sharing.  
- Authentication and business verification.  
- Business-to-domain grouping, verification disputes, revocation, and access delegation.  
- Product catalog, complimentary and paid entitlements, one-off purchases, recurring billing, and cadence scheduling.  
- Consent and authorization records.  
- Controlled outbound email and/or form submission.  
- Dedicated synthetic inbox and reply correlation.  
- Scheduling and job execution.  
- Audit logs and observability.  
- Human review tooling.  
- Product analytics.  
- Billing for the recurring phase.  
- Versioned curriculum and tool-guidance content for personalized AI courses.  
- Content and asset approval, export, and optional implementation integrations.  
- Change detection that distinguishes customer, competitor, source, and methodology changes.  
  
---  
  
## 26. Assumptions to validate  
  
1. Owners will complete a reasonable verification step to protect access to their business report.  
2. A meaningful high-level four-area Overview can be created from a URL with minimal business configuration after verification.  
3. If Response Inspector is selected, owners will authorize a controlled synthetic inquiry when the boundaries are clear.  
4. If Response Inspector is selected, response time and response quality are important enough to motivate payment.  
5. One vertical can be supported with a sufficiently standardized rubric and scenario set.  
6. The product can deliver a useful report with limited manual review.  
7. Periodic monitoring provides recurring value rather than one-time curiosity.  
8. Lead acknowledgement or follow-up is a strong first automation upsell if Response Inspector ships first.  
9. A low-friction verification flow followed immediately by useful report value converts better than a traditional setup project or sales call.  
10. Variable scan and test costs can support attractive gross margins at small-business pricing.  
11. Customers understand and value the distinction between a four-area Overview and a one-area Deep Dive.  
12. At least one inspector can be sold and delivered independently before the full portfolio exists.  
13. Meaningful competitor comparison is possible with a small, explainable set of equivalent scenarios.  
14. Weekly or monthly external changes occur often enough to justify a recurring report without manufacturing activity.  
15. Public customer questions provide actionable self-service insight beyond generic keyword research.  
16. A material segment wants to learn how to apply AI tools to its own problems rather than purchase only managed fixes.  
17. A maintained base curriculum can be personalized safely without creating high manual support effort.  
18. One complimentary Deep Dive is sufficient to demonstrate the added value of inspection depth and motivate purchases without creating excessive acquisition cost.  
19. Customers will pay for additional Deep Dives either once or on a recurring cadence.  
20. Verification and business-level entitlement controls can prevent material abuse without blocking legitimate agencies, franchises, or ownership changes.  
  
---  
  
## 27. Open decisions  
  
These decisions must be resolved through customer discovery or during product-definition work:  
  
1. What is the first vertical?  
2. What is the first country, language, and regulatory market?  
3. Is the first public scan inbound-only or is read-only internal prospect research also used for proactive outreach?  
4. Which business-authority verification methods are supported at launch, and when is manual review or a second signal required?  
5. Which of the four inspector products ships first?  
6. Is the first active channel email, website form, or both if Response Inspector ships first?  
7. How should synthetic inquiries be identified for later CRM cleanup?  
8. What observation window defines acknowledgement, meaningful response, and follow-up?  
9. Which area scores should affect an overall score, and how should different evidence depths be represented?  
10. Should an overall score be shown at all, or should the product emphasize findings and journey completion?  
11. Which findings require human review before delivery?  
12. Is the complimentary Deep Dive entitlement lifetime, time-limited, or renewable after a defined requalification event?  
13. How are related domains, locations, franchises, agencies, ownership changes, and business groups handled for verification and the free entitlement?  
14. How should paid Deep Dives be priced individually, bundled across areas, and discounted when shared evidence is reused?  
15. What is the first recurring price, cadence, and included inspection depth?  
16. Which inspectors and findings justify weekly or fortnightly reporting rather than monthly reporting?  
17. Which external and social sources are legally, technically, and commercially viable in the first market?  
18. Is Customer Question Pulse included in Self-Service monitoring or sold separately?  
19. Is the personalized AI course sold per finding, as a bundle, or as part of a premium subscription?  
20. Which AI tools belong in the maintained base curriculum, and how often must modules be reviewed?  
21. What is the first productized fix for the selected inspector?  
22. What customer data is retained, for how long, and where?  
23. What level of public competitor comparison is useful and defensible?  
  
---  
  
## 28. Future product family  
  
If the initial product establishes demand, the same business profile, journey model, evidence store, communication infrastructure, and recommendation engine can support adjacent products:  
  
1. **Lead Recovery:** acknowledge, qualify, and follow up on inquiries.  
2. **Customer Reactivation:** identify customers likely due to return and prepare campaigns.  
3. **Reputation and Recovery:** request reviews, detect dissatisfaction, and route recovery actions.  
4. **Customer Operations Brief:** summarize leads, lost opportunities, recurring questions, complaints, and recommended actions.  
5. **Knowledge Assistant:** maintain approved answers for recurring customer questions.  
6. **Qualified Pipeline Pilot:** for eligible B2B customers, use approved inspection findings to define a target profile, identify suitable business prospects, prepare personalized outbound outreach, run a capped campaign, and route interested replies or meetings to the customer.  
7. **First Verified Win Pilot:** for an eligible business with a viable offer and a measurable customer journey, pair one verified finding with one bounded resolution and continue through one pre-agreed, attributable commercial result, such as a recovered inquiry, qualified meeting, completed booking, or first sale from an approved campaign.  
  
Qualified Pipeline Pilot is a future hypothesis, not a roadmap commitment or a promise of customer acquisition. It should be positioned as measured B2B outbound prospecting and offered only where the customer's buyers are identifiable businesses. The intended sequence is **inspect -> resolve material conversion and response gaps -> verify readiness -> launch a separately authorized pilot -> measure replies, qualified leads, meetings, and opportunities**. Any pilot must require customer approval of targeting and messages, jurisdiction-aware compliance review, suppression and opt-out handling, explicit budget and volume limits, and a clear pause control. Business Inspector should validate the proposition through a partner or API integration before considering proprietary outreach infrastructure.  
  
First Verified Win Pilot adapts the appeal of a service that closes a founder's first paying customer to Business Inspector's established small-business audience. It is an outcome-based packaging hypothesis across Lead Recovery, conversion improvements, and Qualified Pipeline Pilot, not a general-purpose sales agency or a promise to sell an unvalidated offer. The owner must remain involved in offer validation, material customer conversations, negotiation, and final acceptance because those interactions produce business learning that Business Inspector should not replace.  
  
Eligibility should require evidence of a deliverable offer, capacity to serve the customer, baseline demand or reachable B2B prospects, a defined outcome and attribution window, explicit authorization, and bounded time, spend, and manual effort. Initial validation should use a small fixed-fee pilot, with any success-linked component considered only where attribution is reliable and applicable rules permit it. Measure time to the first verified result, delivery cost, operator hours, disputes or refunds, customer learning, and subsequent paid adoption. When no credible route to a win exists, Business Inspector should recommend customer discovery or offer changes rather than sell the pilot.  
  
These should be treated as later products sharing a common customer-lifecycle engine, not as MVP features.  
  
### Future investigation: SaaS fulfilment infrastructure and affiliate partners  
  
Business Inspector should investigate whether Hercules and other SaaS products can provide the implementation infrastructure for selected recommendations while Business Inspector remains the vendor-neutral diagnostic, decision, and outcome-verification layer. The objective is to help a customer act on a finding without Business Inspector owning helpdesk, messaging, hosting, website-building, workflow-automation, or other operational infrastructure that would be difficult for a solo operator to support reliably.  
  
This should be treated as a fulfilment and commercial-model investigation, not as an MVP dependency or a commitment to Hercules. Potential partner categories include AI application builders, helpdesks, website and form platforms, booking tools, CRM products, communications services, and workflow-automation products. Affiliate revenue may improve the economics of a useful recommendation, but it must not influence inspection findings, scores, severity, or product selection. Any commercial relationship must be clearly disclosed, and the customer must retain access to an independent recommendation or alternative product where appropriate.  
  
The investigation should determine:  
  
- which recurring finding types can be resolved reliably through an external product;  
- whether Business Inspector can translate evidence into an implementation-ready brief, configuration, template, or bounded workflow for the selected partner;  
- whether handoff should use customer instructions, referral links, reusable templates, APIs, MCP, or another supported integration;  
- where responsibility for implementation, data handling, security, billing, customer support, and production reliability begins and ends;  
- whether current partner and affiliate eligibility, attribution, payout, geographic, customer-type, and promotional terms fit the Business Inspector model;  
- whether commissions materially improve unit economics without creating biased recommendations or eroding customer trust;  
- how Business Inspector can avoid vendor lock-in and offer a credible fallback when a partner changes its product, terms, or availability;  
- how much manual intervention each referral or implementation requires and whether the model remains viable for a one-person business; and  
- whether the completed partner-delivered change can be retested against the original finding and recorded as an evidence-backed outcome.  
  
The first validation should be deliberately narrow: select one common finding, compare a small number of appropriate providers, produce a vendor-neutral resolution brief, complete one customer-authorized handoff, and retest the affected customer journey. Measure customer outcome, trust, referral conversion, revenue, support time, failure rate, and ongoing dependency before adding partner fulfilment or affiliate revenue to the roadmap.  
  
---  
  
## 29. Definition of MVP complete  
  
The first inspector MVP is complete when:  
  
1. One target vertical, geography, and inspector product have been selected through concierge validation.  
2. A requester can submit a business URL, complete an approved verification method, and gain access only to the verified business workspace.  
3. An unverified or unrelated user cannot generate, view, share, or redeem report benefits for that business.  
4. The verified business receives a useful free Overview with clearly limited high-level coverage across all four areas.  
5. The verified business can select and redeem one complimentary Deep Dive in the first available full inspection area.  
6. The report contains reproducible evidence, relevant competitor context where applicable, evidence coverage, and clearly labeled uncertainty.  
7. The inspection uses a versioned area-specific rubric, source set, and scenario or question set.  
8. A reviewer can correct, suppress, or approve material findings before delivery.  
9. The business receives prioritized, honest recommendations and can choose at least an independent action plan or one productized provider-assisted path.  
10. The business can mark a recommendation implemented and request a retest.  
11. The retest links before-and-after evidence and states whether the original finding improved, regressed, or remains uncertain.  
12. Customer feedback demonstrates that the free Overview, complimentary Deep Dive, and selected Deep Dive product are useful and that some customers intend to buy another one-off or recurring area.  
13. At least one paid recurring or resolution proposition shows enough demand and viable delivery economics to justify the next release.  
  
If Response Inspector is the selected first product, completion additionally requires verified authorization, a safely executed bounded inquiry, deterministic acknowledgement and meaningful-response timing, response evaluation against a versioned rubric, and technical enforcement of all forbidden actions.  
  
The first MVP requires only high-level Overview coverage across all four areas and one production-quality Deep Dive inspector. It does not require all four full Deep Dive products, Customer Question Pulse, or personalized AI courses. Each later capability becomes complete only when its own requirements and evaluation gates are met.  
  
---  
  
## 30. Reference products and patterns  
  
- [Boring Marketing](https://boringmarketing.com/) — free diagnosis leading to a recurring agent and execution product.  
- [Boring Marketing audit](https://boringmarketing.com/audit) — low-friction, shareable audit from a domain.  
- [Mystery AI / Sleuth](https://andtronai.com/) — public website audit framed as an AI mystery shopper.  
- [DeepCall](https://deepcall.io/) — AI-driven active mystery-shopping calls and structured CX reporting.  
- [FlowCheck](https://flowcheck.be/) — controlled real-browser synthetic monitoring of critical website journeys.  
  
These references validate product patterns, not market demand for this exact product or permission to reproduce proprietary methods.  
  
---  
  
## 31. Next deliverables  
  
This PRD should be followed by:  
  
1. **Product definition:** final target vertical, positioning, packaging, report concept, and pricing hypotheses.  
2. **Portfolio sequencing decision:** scoring of the four inspector products and selection of the first three-to-six-month release.  
3. **Customer-discovery plan:** interview targets, concierge Overviews and Deep Dives, resolution tests, and validation criteria.  
4. **Implementation specification:** shared domain model, first-inspector boundaries, workflows, service interfaces, model contracts, security, consent, and data retention.  
5. **Evaluation specification:** inspector rubrics, question and scenario sets, golden datasets, human-review process, and release thresholds.  
6. **Resolution product definition:** first managed fix or ready-to-approve asset, plus the independent-action experience.  
7. **Recurring product definition:** cadence, source set, change taxonomy, and packaging for Improvement Monitor, Customer Question Pulse, and personalized courses.  
8. **Delivery plan:** milestones, dependencies, build order, acceptance criteria, and launch plan.  
