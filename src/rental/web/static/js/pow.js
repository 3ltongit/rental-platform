/* Proof-of-work për formularin e rezervimit (core/pow.py).
 *
 * Gjen `number` ku SHA-256(salt + number) == challenge dhe e vendos te fusha e fshehur
 * `pow`. Nis sapo formulari shfaqet (edhe pas një rishfaqjeje me gabime nga HTMX), ndaj zakonisht
 * është gati para se klienti të shtypë "Rezervo". Nëse jo, dërgimi pret zgjidhjen.
 * Me Web Crypto kur ka (HTTPS, localhost); përndryshe me SHA-256 në JavaScript.
 */
(() => {
  "use strict";
  const BATCH = 500; // hash-e para se t'i japë radhën faqes (që të mos ngrijë)
  const encoder = new TextEncoder();

  function hex(buffer) {
    return Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, "0")).join("");
  }

  // SHA-256 i thjeshtë për faqet pa Web Crypto (p.sh. http://192.168.x.x në zhvillim).
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  function sha256Fallback(bytes) {
    const length = bytes.length;
    const padded = new Uint8Array(((length + 9 + 63) >> 6) << 6);
    padded.set(bytes);
    padded[length] = 0x80;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 4, length * 8);
    const h = new Uint32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ]);
    const w = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let offset = 0; offset < padded.length; offset += 64) {
      for (let i = 0; i < 16; i++) w[i] = view.getUint32(offset + i * 4);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const t1 = (hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
        const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        hh = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    const out = new DataView(new ArrayBuffer(32));
    h.forEach((value, i) => out.setUint32(i * 4, value));
    return out.buffer;
  }

  const subtle = window.crypto && window.crypto.subtle;
  const sha256 = subtle
    ? (text) => subtle.digest("SHA-256", encoder.encode(text))
    : (text) => Promise.resolve(sha256Fallback(encoder.encode(text)));

  async function solve(challenge) {
    for (let start = 0; start <= challenge.maxnumber; start += BATCH) {
      const end = Math.min(start + BATCH, challenge.maxnumber + 1);
      const hashes = [];
      for (let n = start; n < end; n++) hashes.push(sha256(challenge.salt + n));
      const results = await Promise.all(hashes);
      for (let i = 0; i < results.length; i++) {
        if (hex(results[i]) === challenge.challenge) return start + i;
      }
    }
    throw new Error("pa zgjidhje");
  }

  const pending = new WeakMap(); // input -> Promise e zgjidhjes

  function start(input) {
    if (pending.has(input)) return pending.get(input);
    const challenge = JSON.parse(input.dataset.pow);
    const promise = solve(challenge).then((number) => {
      input.value = JSON.stringify({ ...challenge, number });
    });
    pending.set(input, promise);
    return promise;
  }

  function scan(root) {
    root.querySelectorAll("input[data-pow]").forEach((input) => start(input));
  }

  // HTMX: dërgimi pret derisa sfida të jetë zgjidhur (zakonisht është gati).
  document.addEventListener("htmx:confirm", (event) => {
    const input = event.target.querySelector && event.target.querySelector("input[data-pow]");
    if (!input || input.value) return;
    event.preventDefault();
    start(input).then(() => event.detail.issueRequest(true));
  });
  document.addEventListener("htmx:load", (event) => scan(event.target));
  scan(document);
})();
