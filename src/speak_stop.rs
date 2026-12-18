//! Stop information from the decoder and admission policy for fully buffered sentences.

use std::fmt;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum GenerationStop {
    Eos,
    FrameBudget(usize),
    ContextFull(usize),
}

// Equal limits choose the frame budget. The natural sentence cap has always
// been eligible for a retry when it is reached, including a tie.
pub(crate) fn generation_budget(requested: usize, room: usize) -> (usize, GenerationStop) {
    if room < requested {
        (room, GenerationStop::ContextFull(room))
    } else {
        (requested, GenerationStop::FrameBudget(requested))
    }
}

pub(crate) fn strict_buffered_mode(opt_in: bool, split: bool, keep_stalled: bool) -> bool {
    opt_in && split && !keep_stalled
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum BufferedFailure {
    RequestedBudget(usize),
    ContextFull(usize),
    SentenceBudget(usize),
}

impl fmt::Display for BufferedFailure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match *self {
            Self::RequestedBudget(n) => write!(f, "requested frame budget ({n}) reached before end of speech"),
            Self::ContextFull(n) => write!(f, "remaining context ({n} frames) exhausted before end of speech"),
            Self::SentenceBudget(n) => write!(f, "sentence frame budget ({n}) reached before end of speech on every attempt"),
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum BufferedDecision {
    Accept,
    Retry,
    Reject(BufferedFailure),
}

pub(crate) fn buffered_decision(
    stop: GenerationStop,
    sentence_cap: usize,
    retry_remaining: bool,
) -> BufferedDecision {
    use BufferedDecision::*;
    match stop {
        GenerationStop::Eos => Accept,
        GenerationStop::FrameBudget(n) if n == sentence_cap && retry_remaining => Retry,
        GenerationStop::FrameBudget(n) if n == sentence_cap => Reject(BufferedFailure::SentenceBudget(n)),
        GenerationStop::FrameBudget(n) => Reject(BufferedFailure::RequestedBudget(n)),
        GenerationStop::ContextFull(n) => Reject(BufferedFailure::ContextFull(n)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use BufferedDecision::*;
    use GenerationStop::*;

    #[test]
    fn exact_first_mark_uses_smaller_requested_budget_and_is_not_reported_as_eos() {
        let (limit, stop) = generation_budget(231.min(297), 1680);
        assert_eq!((limit, stop), (231, FrameBudget(231)));
        assert_eq!(buffered_decision(stop, 297, true), Reject(BufferedFailure::RequestedBudget(231)));
    }

    #[test]
    fn neither_context_nor_requested_exhaustion_is_eligible_for_adaptive_retry() {
        let (limit, stop) = generation_budget(231.min(297), 71);
        assert_eq!((limit, stop), (71, ContextFull(71)));
        for retries in [false, true] {
            assert_eq!(buffered_decision(stop, 297, retries), Reject(BufferedFailure::ContextFull(71)));
            assert_eq!(buffered_decision(FrameBudget(0), 297, retries), Reject(BufferedFailure::RequestedBudget(0)));
        }
    }

    #[test]
    fn sentence_limit_retries_are_bounded_and_never_admit_final_stall() {
        let (limit, stop) = generation_budget(400.min(297), 1680);
        assert_eq!((limit, stop), (297, FrameBudget(297)));
        assert_eq!(buffered_decision(stop, 297, true), Retry);
        assert_eq!(buffered_decision(stop, 297, false), Reject(BufferedFailure::SentenceBudget(297)));
        // A successful retry is accepted once, with its own EOS.
        assert_eq!(buffered_decision(Eos, 297, false), Accept);
    }

    #[test]
    fn limit_ties_retain_the_original_automatic_sentence_retry() {
        let (limit, stop) = generation_budget(297.min(297), 297);
        assert_eq!((limit, stop), (297, FrameBudget(297)));
        assert_eq!(buffered_decision(stop, 297, true), Retry);
        let (limit, stop) = generation_budget(231.min(297), 231);
        assert_eq!((limit, stop), (231, FrameBudget(231)));
        assert_eq!(buffered_decision(stop, 297, true), Reject(BufferedFailure::RequestedBudget(231)));
    }

    #[test]
    fn eos_is_distinct_from_limit_even_on_last_allowed_model_step() {
        for retry in [false, true] {
            for n in [64, 231, 297, usize::MAX] {
                assert_eq!(buffered_decision(Eos, n, retry), Accept);
            }
        }
    }

    #[test]
    fn keep_stalled_no_split_and_opt_out_never_enter_strict_policy() {
        assert!(strict_buffered_mode(true, true, false));
        for keep in [false, true] {
            assert!(!strict_buffered_mode(false, true, keep));
            assert!(!strict_buffered_mode(true, false, keep));
        }
        assert!(!strict_buffered_mode(true, true, true));
    }
}
