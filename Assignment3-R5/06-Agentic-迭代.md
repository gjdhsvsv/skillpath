# How we challenged generated work

We gave the implementation agent a task expressed as a learner action. A separately instructed agent received the expected behaviour and a versioned copy. Its job was to find an input that would falsify the claim. Both used the same product rules. The second run gave us a different test design, with the possibility of shared model biases.

## The old form knew too much

Our first approach to optional outcomes handled a missing result. Independent testing sent what the Part II client actually produced. The form in `frontend/src/journal.ts` populated `completed` by default. Both manual recording and journal extraction could turn that value into a completion in the pilot, even during a write pause.

We changed the compatibility rule for fresh requests and kept replay of earlier successful requests. We then exercised the original payload, a new key, a retry, a paused account and an ordinary account. The durable improvement was a fixture based on a real legacy form. A hand-written “old client” with the field omitted had missed the problem.

## A valid migration still broke restoration

R2 added names to old goal drafts. The generated check constrained their length and rejected blank text. The running database accepted it. A real dump and restore exposed a difference in how PostgreSQL represented the grouped range expression. The restored structure fingerprint differed.

We compared the inventories and isolated the check. Rewriting the same bounds as three flat conditions preserved the rule and the strict comparison. The earlier S7 and R1 recovery scenarios and the new R2 case then worked across databases. Relaxing the verifier would have hidden the signal.

## Testing the test harness

We froze inputs, isolated synthetic accounts, retained original failures and compared observable effects such as the number of writes. The R5 evidence checker itself needed review. Python optimisation could remove assertion-based checks. A loop over supplied acknowledgements could also overlook a missing entry. The revised checker refuses optimised execution explicitly, requires the expected set and compares the original key time for the erased entry. The review exercised 65 altered inputs.

The best division of labour was to let an agent generate many variations, then require a specific counterexample and a repeatable observation before accepting a fix. Agreement between two plausible written explanations gave us little protection.

[Historical payload](evidence/part-ii.md) · [Implementation trail](evidence/iterations.md) · [Independent checks E8](evidence/README.md#E8)
