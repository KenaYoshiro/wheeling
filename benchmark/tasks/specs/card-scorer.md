A score keeper for Tarnhelm, a card game we made up. `score HAND [HAND ...]` prints a JSON array with one number per hand.

A hand is 1 to 9 cards separated by commas, like `R7,G7,B2,S`. A card is a colour (R, G or B) and a rank from 1 to 9, or
`S`, the Shadow (at most one). Scoring:

1. Every coloured card scores its rank.
2. A **pair** (exactly two cards of one rank) adds 5. **Three of a kind** adds 20 instead.
3. A **river** is three or more cards of one colour with consecutive ranks. Each river adds 4 per card.
4. The Shadow scores nothing itself, but doubles the highest-ranked coloured card (once, before bonuses).
5. A hand with cards of only one colour, at least four of them, not counting the Shadow, adds 15.
6. If the hand has no pair, no three of a kind and no river, 3 is taken off, but never below 0.

A malformed hand (unknown card, the same card twice, too many cards) is an error (non-zero exit code).
