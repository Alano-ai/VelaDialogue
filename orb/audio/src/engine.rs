//! Sample and completion queues shared by the WASAPI thread and the session owner.
//! No Python callbacks, inference or file access on the audio thread.
use std::collections::VecDeque;
use std::time::{Duration, Instant};

pub const INPUT: usize = 512;
pub const OUTPUT: usize = 240;
const RATE: f64 = 24_000.0;
const PACKETS: usize = 160;
const MAX_CLIPS: usize = 4;

pub enum Packet {
    Capture([f32; INPUT]),
    Reference([f32; OUTPUT]),
}

struct Clip {
    pcm: Vec<f32>,
    tag: u64,
    offset: usize,
}

#[derive(Debug, PartialEq)]
pub enum Event {
    First,
    Phrase(u64),
    End,
}

pub struct Engine {
    // The capture and reference blocks are read in acquisition order.
    packets: VecDeque<Packet>,
    input: [f32; INPUT],
    input_pos: usize,
    output: [f32; OUTPUT],
    output_pos: usize,
    lost: bool,
    key: u64,
    clips: VecDeque<Clip>,
    // Finished allocations are returned to the producer for deallocation.
    retired: VecDeque<Vec<f32>>,
    events: VecDeque<(Instant, Event)>,
    paused: bool,
    started: bool,
    finishing: bool,
    through: Instant,
}

impl Engine {
    pub fn new() -> Self {
        Self {
            packets: VecDeque::with_capacity(PACKETS),
            input: [0.; INPUT],
            input_pos: 0,
            output: [0.; OUTPUT],
            output_pos: 0,
            lost: false,
            key: 0,
            paused: false,
            started: false,
            finishing: false,
            clips: VecDeque::with_capacity(MAX_CLIPS),
            retired: VecDeque::with_capacity(MAX_CLIPS),
            events: VecDeque::with_capacity(64),
            through: Instant::now(),
        }
    }

    pub fn reset(&mut self, key: u64, now: Instant) {
        // Preserve already audible completions for an atomic cancel + settle.
        self.events.retain(|(when, _)| *when <= now);
        self.key = key;
        self.paused = false;
        self.started = false;
        self.finishing = false;
        self.clips.clear();
        self.retired.clear();
        self.through = now;
    }

    pub fn pause(&mut self, value: bool) {
        self.paused = value;
    }

    pub fn ready(&self) -> bool {
        self.finishing || !self.clips.is_empty()
    }

    pub fn capacity(&self, key: u64) -> i32 {
        if key != self.key {
            -1
        } else if self.clips.len() == MAX_CLIPS {
            0
        } else {
            1
        }
    }

    pub fn append(&mut self, key: u64, tag: u64, pcm: Vec<f32>) -> i32 {
        let space = self.capacity(key);
        if space != 1 {
            return space;
        }
        self.retired.clear();
        self.clips.push_back(Clip {
            pcm,
            tag,
            offset: 0,
        });
        1
    }

    pub fn finish(&mut self, key: u64) {
        if key == self.key {
            self.finishing = true;
        }
    }

    pub fn event(&mut self, now: Instant) -> Option<(Instant, Event)> {
        if self.events.front().is_some_and(|(when, _)| *when <= now) {
            self.events.pop_front()
        } else {
            None
        }
    }

    pub fn discontinuity(&mut self) {
        self.input_pos = 0;
        self.output_pos = 0;
        self.packets.clear();
        self.lost = true;
    }

    pub fn pop(&mut self) -> Result<Option<Packet>, ()> {
        if self.lost {
            self.lost = false;
            return Err(());
        }
        Ok(self.packets.pop_front())
    }

    fn push(&mut self, packet: Packet) {
        if self.packets.len() == PACKETS {
            self.discontinuity();
        }
        if !self.lost {
            self.packets.push_back(packet);
        }
    }

    pub fn capture(&mut self, mut samples: &[f32]) {
        if self.lost {
            return;
        }
        while !samples.is_empty() {
            let n = samples.len().min(INPUT - self.input_pos);
            self.input[self.input_pos..self.input_pos + n].copy_from_slice(&samples[..n]);
            self.input_pos += n;
            if self.input_pos == INPUT {
                self.input_pos = 0;
                self.push(Packet::Capture(self.input));
                if self.lost {
                    break;
                }
            }
            samples = &samples[n..];
        }
    }

    fn reference(&mut self, mut samples: &[f32]) {
        if self.lost {
            return;
        }
        while !samples.is_empty() {
            let n = samples.len().min(OUTPUT - self.output_pos);
            self.output[self.output_pos..self.output_pos + n].copy_from_slice(&samples[..n]);
            self.output_pos += n;
            if self.output_pos == OUTPUT {
                self.output_pos = 0;
                self.push(Packet::Reference(self.output));
                if self.lost {
                    break;
                }
            }
            samples = &samples[n..];
        }
    }

    pub fn render(&mut self, samples: &mut [f32], dac: Instant) {
        samples.fill(0.);
        if !self.paused {
            let start = dac.max(self.through);
            let mut pos = 0;
            while pos < samples.len() {
                let Some(clip) = self.clips.front_mut() else {
                    break;
                };
                let n = (samples.len() - pos).min(clip.pcm.len() - clip.offset);
                samples[pos..pos + n].copy_from_slice(&clip.pcm[clip.offset..clip.offset + n]);
                if !self.started {
                    self.started = true;
                    self.events.push_back((start, Event::First));
                }
                pos += n;
                clip.offset += n;
                self.through = start + Duration::from_secs_f64(pos as f64 / RATE);
                if clip.offset == clip.pcm.len() {
                    if clip.tag != 0 {
                        self.events
                            .push_back((self.through, Event::Phrase(clip.tag)));
                    }
                    if let Some(clip) = self.clips.pop_front() {
                        self.retired.push_back(clip.pcm);
                    }
                }
            }
            if self.finishing && self.clips.is_empty() {
                self.finishing = false;
                self.events.push_back((self.through, Event::End));
            }
        }
        self.reference(samples);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn revoked_audio_and_delayed_playout() {
        let mut e = Engine::new();
        let now = Instant::now();
        e.reset(8, now);
        assert_eq!(e.append(7, 1, vec![0.5; OUTPUT]), -1);
        e.pause(true);
        e.append(8, 2, vec![0.5; OUTPUT]);
        e.append(8, 3, vec![-0.25; OUTPUT]);
        e.finish(8);
        let mut out = [1.; OUTPUT * 2];
        e.render(&mut out, now);
        assert_eq!(out, [0.; OUTPUT * 2]);
        assert!(e.event(now).is_none());
        e.pause(false);
        let dac = now + Duration::from_millis(25);
        e.render(&mut out, dac);
        assert_eq!(&out[..OUTPUT], &[0.5; OUTPUT]);
        assert_eq!(&out[OUTPUT..], &[-0.25; OUTPUT]);
        assert!(e.event(now).is_none());
        assert_eq!(e.event(dac), Some((dac, Event::First)));
        let cut = dac + Duration::from_millis(10);
        e.reset(9, cut);
        assert_eq!(e.event(cut), Some((cut, Event::Phrase(2))));
        assert!(e.event(cut + Duration::from_secs(1)).is_none());
        e.render(&mut out, cut);
        assert_eq!(out, [0.; OUTPUT * 2]);
    }

    #[test]
    fn arbitrary_packet_sizes_keep_reference_alignment() {
        let mut e = Engine::new();
        let pcm: Vec<_> = (0..INPUT * 3).map(|x| x as f32).collect();
        e.append(0, 0, pcm.clone());
        for x in pcm.chunks(173) {
            e.capture(x);
            e.render(&mut vec![0.; x.len()], Instant::now());
        }
        let (mut signal, mut reference) = (Vec::new(), Vec::new());
        while let Some(p) = e.pop().unwrap() {
            match p {
                Packet::Capture(x) => signal.extend(x),
                Packet::Reference(x) => reference.extend(x),
            }
        }
        assert_eq!(signal, pcm);
        assert_eq!(reference, pcm[..6 * OUTPUT]);
    }

    #[test]
    fn deadlines_and_backpressure() {
        let mut e = Engine::new();
        for _ in 0..MAX_CLIPS {
            assert_eq!(e.append(0, 0, vec![1.; 60]), 1);
        }
        assert_eq!(e.append(0, 0, vec![1.]), 0);
        e.finish(0);
        let now = Instant::now();
        e.render(&mut [0.; OUTPUT], now);
        assert_eq!(e.event(now), Some((now, Event::First)));
        let end = now + Duration::from_millis(10);
        assert_eq!(e.event(end), Some((end, Event::End)));
        assert!(!e.ready());
        for _ in 0..=PACKETS {
            e.capture(&[0.; INPUT]);
        }
        assert!(e.pop().is_err());
        assert!(e.pop().unwrap().is_none());
        e.capture(&[1.; INPUT]);
        assert!(matches!(e.pop().unwrap(), Some(Packet::Capture(_))));
    }
}
