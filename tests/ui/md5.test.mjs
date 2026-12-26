import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { md5 } from '../../extension/kokindle/data/md5.mjs';

test('md5 known vectors', () => {
  assert.equal(md5(''), 'd41d8cd98f00b204e9800998ecf8427e');
  assert.equal(md5('a'), '0cc175b9c0f1b6a831c399e269772661');
  assert.equal(md5('abc'), '900150983cd24fb0d6963f7d28e17f72');
  assert.equal(md5('message digest'), 'f96b697d7cb7938d525a2f31aaf161d0');
  assert.equal(md5('12345678901234567890123456789012345678901234567890123456789012345678901234567890'), '57edf4a22be3c955ac49da2e2107b67a');
});

test('md5 matches node crypto, including UTF-8 and block edges', () => {
  for (const s of ['é', 'pässwörd', '日本語', '😀 emoji', 'x'.repeat(55), 'x'.repeat(56), 'x'.repeat(63), 'x'.repeat(64), 'x'.repeat(65), 'x'.repeat(200)]) {
    assert.equal(md5(s), createHash('md5').update(s, 'utf8').digest('hex'), s);
  }
});

test('md5 K table is the RFC 1321 one (no Math.sin on the device)', async () => {
  const { K } = await import('../../extension/kokindle/data/md5.mjs');
  assert.equal(K.length, 64);
  for (let i = 0; i < 64; i++) assert.equal(K[i], Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296) >>> 0, `K[${i}]`);
});
