"""What VerboTech 2.0 understands about an answer.

Two rules hold everywhere in this package:

* A model's observation about an answer must quote it. The quote is looked up in
  the transcript, and an observation whose quote is not there is dropped.
* Models give one of five levels, never a number out of 100. The levels are
  ordinal judgements, and a "73" would claim precision that is not there.
"""
