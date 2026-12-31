/* The sound of a live call that runs over the page's own connection (openSocketLine in live.js), next to the
   sound card: "ear" cuts what the microphone hears into pieces of 20 ms, "mouth" plays Jarvis's voice as it
   comes in. The browser runs them in a thread of their own, so a busy page never makes the call stutter. */

const PIECE = 320; // 20 ms at 16 kHz
const AHEAD = 2400; // 0.1 s at 24 kHz: a piece that comes a little late is not heard as a gap

class Ear extends AudioWorkletProcessor {
  constructor() {
    super();
    this.piece = new Int16Array(PIECE);
    this.filled = 0;
  }

  process([input]) {
    for (const value of input[0] || []) {
      this.piece[this.filled] = Math.max(-1, Math.min(1, value)) * 32767;
      this.filled += 1;
      if (this.filled < PIECE) continue;
      this.port.postMessage(this.piece.buffer, [this.piece.buffer]);
      this.piece = new Int16Array(PIECE);
      this.filled = 0;
    }
    return true;
  }
}

class Mouth extends AudioWorkletProcessor {
  constructor() {
    super();
    this.empty();
    this.held = false; // the user talks: what is here waits
    this.port.onmessage = ({ data }) => {
      if (data === "clear") this.empty();
      else if (typeof data === "string") this.held = data === "hold";
      else {
        this.pieces.push(new Int16Array(data));
        this.waiting += data.byteLength / 2;
      }
    };
  }

  empty() {
    this.pieces = [];
    this.at = this.waiting = this.quiet = 0;
    this.playing = false;
  }

  process(_, [output]) {
    const sound = output[0];
    // The start of a voice waits for a little more of it; the end of one is shorter than that and waits no longer
    if (this.waiting && !this.playing) this.quiet += sound.length;
    if (this.waiting >= AHEAD || this.quiet >= AHEAD) this.playing = true;
    if (this.held || !this.playing) return true;
    for (let i = 0; i < sound.length && this.pieces.length; i += 1) {
      sound[i] = this.pieces[0][this.at] / 32768;
      this.at += 1;
      this.waiting -= 1;
      if (this.at < this.pieces[0].length) continue;
      this.pieces.shift();
      this.at = 0;
    }
    if (!this.waiting) this.empty();
    return true;
  }
}

registerProcessor("ear", Ear);
registerProcessor("mouth", Mouth);
