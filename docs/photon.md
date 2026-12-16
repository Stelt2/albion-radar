# Photon protocol layer

This page is the reference for `ass_radar/photon/`. It covers the wire format,
the deserializer, the encrypted handshake, payload rewriting and the XOR
position decoding.

Define the terms first:

- **Datagram**: One UDP packet.
- **Command**: One record inside a datagram header. A datagram holds several.
- **Message**: A request, response or event inside a command. A large message
  can be split into fragments.
- **Key sync**: An event that carries the 8-byte XOR code for positions.
- **Split handshake**: The relay presents its own Diffie-Hellman value to each
  side, so it can decode both directions.

## Module map

```
types       ByteArray, EventData, OperationRequest, OperationResponse
deserializer  Varints, type table, permissive and strict decoders
events      post_process_event/request/response (routed code, move x/y)
packet      PhotonParser: header, commands, fragments, message types
keysync     KEY_SYNC_EVENT_CODES = {600, 602}
dh          MODP-768 key exchange, AES key derivation
encrypted   Find, decrypt and re-encrypt ciphertext in a buffer
rewrite     Find and replace a DH public value in a payload
split_dh    Full per-flow session: rewrite, translate, retain fragments
```

Import order follows that list. No module imports a later one.

## `types.py`

| Name | Definition |
| --- | --- |
| `ByteArray(bytes)` | A bytes subclass that knows how to become JSON |
| `Buffer` | Alias of `ByteArray` |
| `ByteArray.to_json_value()` | Returns `{"type": "Buffer", "data": [int, ...]}` |
| `EventData` | `code: int`, `parameters: dict[int, Any]` |
| `OperationRequest` | `operation_code: int`, `parameters: dict[int, Any]` |
| `OperationResponse` | `operation_code: int`, `return_code: int`, `debug_message: str = ""`, `parameters: dict[int, Any]` |

The three dataclasses are mutable. Parameter keys are small integers, one per
protocol field.

## `deserializer.py`

### Type tags

| Tag | Name | Tag | Name |
| --- | --- | --- | --- |
| 0 | `TYPE_UNKNOWN` | 19 | `CUSTOM` |
| 2 | `BOOLEAN` | 20 | `DICTIONARY` |
| 3 | `BYTE` | 21 | `HASHTABLE` |
| 4 | `SHORT` | 23 | `OBJECT_ARRAY` |
| 5 | `FLOAT` | 24 | `OPERATION_REQUEST` |
| 6 | `DOUBLE` | 25 | `OPERATION_RESPONSE` |
| 7 | `STRING` | 26 | `EVENT_DATA` |
| 8 | `NULL` | 27 | `BOOL_FALSE` |
| 9 | `COMPRESSED_INT` | 28 | `BOOL_TRUE` |
| 10 | `COMPRESSED_LONG` | 29-34 | Zero variants |
| 11 | `INT1` | 64 | `ARRAY` (bit flag) |
| 12 | `INT1_NEG` | 128 | `CUSTOM_TYPE_SLIM_BASE` |
| 13 | `INT2` | | |
| 14 | `INT2_NEG` | | |
| 15 | `LONG1` | | |
| 16 | `LONG1_NEG` | | |
| 17 | `LONG2` | | |
| 18 | `LONG2_NEG` | | |

Limits: `MAX_ARRAY_SIZE = 65536`, `MAX_STRICT_DECODE_DEPTH = 64`.

### Limits object

```python
PhotonDecodeLimits(max_message_bytes=1048576, max_values=4096, max_depth=64)
```

It is frozen and validates that each field is a non-negative `int` and that
`max_depth <= 64`. `LIVE_DECODE_LIMITS = PhotonDecodeLimits()` is the default
for live traffic.

### Read helpers

| Function | Reads |
| --- | --- |
| `read_compressed_uint32(reader)` | A 7-bit varint, up to 5 bytes |
| `read_compressed_uint64(reader)` | A 7-bit varint, up to 10 bytes |
| `read_compressed_int32(reader)` | Zig-zag int32 |
| `read_compressed_int64(reader)` | Zig-zag int64 |
| `read_int16(reader)` | Signed 16-bit, little-endian |
| `read_uint16(reader)` | Unsigned 16-bit |
| `read_float32(reader)` | 32-bit float |
| `read_float64(reader)` | 64-bit float |
| `read_string(reader)` | Length-prefixed UTF-8, `errors="replace"` |
| `deserialize_value(reader, type_code, *, depth=0)` | One typed value |

### Permissive API

| Function | Raises only when |
| --- | --- |
| `deserialize_event(data, limits=None)` | The payload has no code byte |
| `deserialize_request(data, limits=None)` | The same |
| `deserialize_response(data, limits=None)` | Fewer than 3 bytes |

The permissive path fills a truncated value with `0`, `""`, `{}` or `[]`. This
keeps a live relay alive on a damaged packet, but it can hide damage. Use the
strict API when you must know.

`*_live` variants (`deserialize_event_live`, `_request_live`,
`_response_live`) use `LIVE_DECODE_LIMITS`.

Response layout: one byte operation code, a signed 16-bit return code, then one
typed debug value. A `str` debug value becomes `debug_message`. A `list[str]`
becomes `parameters[0]`, which the market-order responses use. Then comes the
parameter table.

Parameter table layout: a compressed-uint32 count, then `(key byte, type byte,
value)` for each entry. In the permissive path, a duplicate key overwrites the
earlier value.

### Strict API and error codes

| Function | Behaviour |
| --- | --- |
| `deserialize_event_strict(data, limits=None)` | Raises on any defect |
| `deserialize_request_strict(data, limits=None)` | The same |
| `deserialize_response_strict(data, limits=None)` | The same |

`PhotonDecodeError(ValueError)` carries `message` and `code`. The code defaults
to the message text.

| Code | Meaning |
| --- | --- |
| `message_size_limit` | Payload longer than `max_message_bytes` |
| `truncated_value` | A value or header ends early |
| `value_limit` | More values than `max_values` |
| `depth_limit` | Nesting deeper than `max_depth` |
| `invalid_varint` | A varint is too long or malformed |
| `invalid_utf8` | A string is not valid UTF-8 |
| `unsupported_type` | An unknown type tag |
| `duplicate_key` | A duplicate parameter or dictionary key |
| `invalid_dictionary_key` | A dictionary key is not valid |
| `trailing_bytes` | Bytes remain after the table |

```python
from ass_radar.photon.deserializer import PhotonDecodeError, deserialize_event_strict

try:
    event = deserialize_event_strict(payload)
except PhotonDecodeError as error:
    print(error.code)
```

### JSON conversion

| Function | Effect |
| --- | --- |
| `to_jsonable(value)` | `ByteArray` becomes `{"type": "Buffer", "data": [...]}`, dict keys become strings, tuples become lists |
| `is_finite_float(value)` | `False` for NaN and infinities |

## `events.py`: post-processing

| Function | Effect |
| --- | --- |
| `post_process_event(event)` | Sets `parameters[252] = event.code` if absent; for code 3, extracts `x` and `y` |
| `post_process_request(request)` | Sets `parameters[253] = operation_code` if absent |
| `post_process_response(response)` | The same with the operation code |

Move extraction: parameter `1` must be bytes-like and at least 17 bytes. The
values are read as little-endian floats from offsets 9 and 13, then written to
parameters `4` and `5`. A NaN or infinite result is dropped, not stored.

## `packet.py`: framing

### Constants

| Name | Value |
| --- | --- |
| `PHOTON_HEADER_LENGTH` | 12 |
| `COMMAND_HEADER_LENGTH` | 12 |
| `FRAGMENT_HEADER_LENGTH` | 20 |
| `MAX_FRAGMENT_COUNT` | 4096 |
| `MAX_REASSEMBLED_MESSAGE_SIZE` | 1048576 |
| `MAX_PENDING_SEGMENTS` | 64 |
| `MAX_PENDING_SEGMENT_BYTES` | 16777216 |
| `PHOTON_INIT_MAGIC` | `e9712dd5` |

### Commands

| Code | Name | Fixed length |
| --- | --- | --- |
| 1 | `ACK` | 20 |
| 2 | `CONNECT` | 44 |
| 3 | `VERIFY_CONNECT` | 44 |
| 4 | `DISCONNECT` | 12 |
| 5 | `PING` | 12 |
| 6 | `SEND_RELIABLE` | variable |
| 7 | `SEND_UNRELIABLE` | variable |
| 8 | `SEND_FRAGMENT` | variable |
| 11 | `SEND_UNSEQUENCED` | variable |
| 12 | `FETCH_SERVER_TIMESTAMP` | 12 |

A control command with any other length is a parse error.

### Message types

| Value | Name |
| --- | --- |
| 2 | `MSG_REQUEST` |
| 3 | `MSG_RESPONSE` |
| 4 | `MSG_EVENT` |
| 7 | `MSG_RESPONSE_ALT` |
| 130 | `MSG_ENCRYPTED_REQUEST` |
| 131 | `MSG_ENCRYPTED_RESPONSE` |
| 132 | `MSG_ENCRYPTED_EVENT` |

`ENCRYPTED_MESSAGE_TYPES = {130, 131, 132}`.

### `PhotonParser`

```python
PhotonParser(
    on_event=None, on_request=None, on_response=None, on_encrypted=None,
    on_parse_error=None, on_frame=None, on_raw_message=None,
    can_reserve_fragment=None, should_abort=None,
)
```

`receive_packet(payload)` decodes one datagram and returns `True` unless
`should_abort()` asks to stop. A call from inside a callback is rejected with
`reentrant packet receive rejected`.

Decode order:

1. **Init magic.** If the datagram starts with `PHOTON_INIT_MAGIC`, all pending
   fragments are dropped with reason `photon_init_reset`, a `photon_init` frame
   is emitted, and decoding stops. `initStage` is byte 4 and `initChannel` is
   byte 5.
2. **Header.** The datagram needs 12 bytes. Byte 2 is `flags`, byte 3 is
   `commandCount`, and `encrypted = bool(flags & 1)`. An encrypted datagram
   emits a `packet` frame, calls `on_encrypted`, and returns `False`. The
   parser does not decrypt.
3. **Commands.** Each command starts at offset 12 and has: type, channel, flags,
   a big-endian length at bytes 4:8, and a big-endian sequence at bytes 8:12.
   The payload length is `commandLength - 12`.
4. **Message body.** For unreliable and unsequenced commands, a 4-byte prefix is
   skipped. The message type is the byte after the prefix, and the data starts
   two bytes later.
5. **Trailing bytes.** Any bytes after the last command are a parse error:
   `trailing bytes after commands`.

A decode failure calls `on_parse_error` with `message decode failed` and does
not raise.

### Frames

`on_frame` receives diagnostic dictionaries. The `kind` values are:

| `kind` | Fields |
| --- | --- |
| `packet` | `packetLength`, `flags`, `encrypted`, `commandCount` |
| `command` | `commandIndex`, `commandType`, `commandChannelId`, `commandFlags`, `commandSequence`, `commandLength`, `commandPayloadLength`, `commandHeaderPreviewHex`, `supported`, `commandDisposition` |
| `message` | `commandIndex`, `transport`, `messageType`, `encrypted`, `payloadLength`, `payloadSha256`, `payloadPreviewHex` |
| `fragment` | Fragment header values |
| `fragment_lifecycle` | Segment status and reason |
| `photon_init` | `initStage`, `initChannel` |

### Fragment reassembly

A `SEND_FRAGMENT` payload starts with a 20-byte header: `startSequence`,
`fragmentCount`, `fragmentNumber`, `totalLength` and `fragmentOffset`, all
big-endian uint32.

- Segments are keyed by `(channelId, startSequence)`.
- Rejected with a reason: `fragment_count`, `fragment_number`, `total_length`,
  `empty_fragment`, `fragment_bounds`, `metadata_mismatch`,
  `conflicting_retransmission`, `overlap`, `fragment_gap`.
- An identical retransmission is ignored with `status='retransmitted'`.
- The oldest segment is evicted when `MAX_PENDING_SEGMENTS` or
  `MAX_PENDING_SEGMENT_BYTES` is met.
- A complete message is decoded with `transport='fragment'`.
- `finalize()` drops incomplete segments with `incomplete` or `end_of_stream`
  and returns `False` when any existed.

Compatibility methods: `feed`, `feed_one`, `parse_fragment`, `handle_reliable`.

## `encrypted.py`

The cipher is AES-256-CBC with a fixed 16-byte all-zero IV. `AES_BLOCK_SIZE = 16`.
A key must be exactly 32 bytes, or the call raises `ValueError("<name> must be
a 32-byte AES-256 key")`.

| Name | Purpose |
| --- | --- |
| `EncryptedMessageTarget` | One ciphertext range: `message_type`, offsets, lengths, `encrypted_payload_slice` |
| `find_encrypted_message_targets(payload)` | Lists the ranges of message types 130, 131, 132 |
| `EncryptedTranslationResult` | `payload`, `translated`, `events` |
| `translate_encrypted_messages(payload, *, source_key, target_key, direction, on_key_sync=None, on_decrypted_payload=None)` | Decrypt with `source_key`, encrypt with `target_key`, write back at the same offset |
| `ReliablePayloadTranslationResult` | The same for one reliable payload |
| `translate_encrypted_reliable_payload(payload, *, source_key, target_key, direction, event_context=None, on_key_sync=None, on_decrypted_payload=None)` | Expects `payload[1]` to be an encrypted type; returns `payload[:2] + ciphertext` |
| `probe_decrypted_payload(payload, *, outer_message_type)` | Describes what the plaintext could be, without returning it |
| `extract_key_sync_codes(payload, *, outer_message_type)` | Reads event 600 or 602 and returns the 8-byte XOR code |

Ciphertext that is empty or not a multiple of 16 is left unchanged with
`status="not_block_aligned"`. The relay treats that as a signal to stop.

`probe_decrypted_payload` returns `outerMessageType`, `payloadLength`,
`candidateCount`, `keySyncCandidateObserved` and up to 8 candidates. A candidate
holds `shape`, `kind`, `eventCode` or `operationCode`, `realEventCode` or
`realOperationCode`, `returnCode`, up to 32 sorted parameter keys, and
`byteArrayParameterLengths`. For a response with routed code 41 it adds a
`changeCluster` summary: `mapIdLength`, `mapIdKind` (`random_dungeon`, `mists`,
`tunnel`, `regular`, `empty`), `parameter3Length`, `parameter3Sha256` and
`parameter3LastByte`.

Translation event dictionaries use `eventType="encrypted_translate"` and carry
`direction`, `messageType`, offsets, `ciphertextSha256`, `status`, and for a
translation `translatedCiphertextSha256`, `decryptedPayloadSha256`,
`decryptedProbe`, `sourceAesKeySha256` and `targetAesKeySha256`. All hashes are
strings prefixed `sha256:`.

## `dh.py`

| Name | Value or behaviour |
| --- | --- |
| `MODP_768_PRIME_HEX` | A 768-bit MODP prime, 96 bytes |
| `MODP_768_BYTE_LENGTH` | 96 |
| `ALBION_DH_GENERATOR` | 22 |
| `public_from_private(private_value, *, generator=22)` | 96-byte big-endian public value |
| `shared_secret_from_public(public_value, private_value)` | Shared secret bytes; bad value gives `ValueError` |
| `derive_aes_key(shared_secret)` | `sha256(secret).digest()`, 32 bytes |
| `validate_public_value(public_value)` | `PublicValueValidation(valid, reason, bit_length)` |
| `simulate_split_handshake(...)` | `SplitHandshakeSimulation` with both sides' values and keys |

Validation reasons: `expected 96 bytes`, `value must be greater than 1`,
`value must be less than p - 1`, or `ok`.

A private value must be in `[2, p - 2]`, or the call raises
`ValueError("DH private value must be between 2 and p - 2.")`.

`simulate_split_handshake` takes `observed_client_public`,
`observed_server_public`, `proxy_client_side_private` and
`proxy_server_side_private`. It returns `public_for_client`,
`public_for_server`, `client_side_secret`, `server_side_secret`,
`client_side_aes_key` and `server_side_aes_key`. Use it to check a capture
offline.

## `rewrite.py`

| Name | Value |
| --- | --- |
| `CMD_SEND_RELIABLE` | 6 |
| `CMD_SEND_UNRELIABLE` | 7 |
| `find_public_value_target(payload, *, expected_message_type=None)` | Walks the commands and returns the first valid 96-byte value |
| `rewrite_public_value(payload, replacement_public_value, *, expected_message_type=None)` | Returns `PublicValueRewrite(payload, target, original_payload_sha256, rewritten_payload_sha256)` |

Handshake shape: message type 6 carries the client public value after a 5-byte
prefix. Message type 7 carries the server public value after an 8-byte prefix.

Errors:

| Message | Cause |
| --- | --- |
| `expected 96-byte DH public value, got N bytes` | The replacement is the wrong size |
| `invalid replacement DH public value: <reason>` | The replacement fails validation |
| `no handshake public value found for expected messageType N` | No value of that type |
| `no handshake public value found` | No value at all |

## `split_dh.py`

`SplitDhSession(*, proxy_client_side_private=None, proxy_server_side_private=None,
on_key_sync=None, on_decrypted_payload=None)`.

A missing private value is generated with
`secrets.randbelow(MODP_768_PRIME - 3) + 2`. The proxy public values exist after
construction. The observed public values and the two AES keys stay `None` until
each side completes its handshake.

`process_packet(*, direction, payload)` runs in this order:

1. **Fragments.** If the datagram holds fragment commands, buffer it. When the
   message is complete, translate it and rewrite the retained original packets.
   A delayed result has `payload=b""` and must not be forwarded.
2. **Encrypted payload.** Translate with the two keys for the direction. If a
   key is missing, return `status="missing_keys"` and leave the packet untouched.
3. **Handshake.** For `client_to_upstream`, rewrite message type 6 with
   `public_for_server` and derive the client-side key. For
   `upstream_to_client`, rewrite message type 7 with `public_for_client` and
   derive the server-side key.

Translation keys:

| Direction | Source key | Target key |
| --- | --- | --- |
| `client_to_upstream` | client side | server side |
| `upstream_to_client` | server side | client side |

Result type `SplitDhProcessResult`:

| Field | Meaning |
| --- | --- |
| `payload` | The rewritten packet, or `b""` when delayed |
| `rewritten` | Whether a public value changed |
| `event` | The main diagnostic event |
| `delayed` | True when the transport must not forward |
| `extra_payloads` | Other packets to send first |
| `additional_events` | More diagnostics |
| `transport_stream_lost` | True when retained packets were retired |
| `output_payloads` | `()` when delayed, else `(payload, *extra_payloads)` |
| `events` | `(event, *additional_events)` |

Limits:

| Name | Value |
| --- | --- |
| `MAX_PENDING_FRAGMENT_SEGMENTS` | 64 |
| `MAX_PENDING_FRAGMENT_BYTES` | 16777216 |
| `MAX_RETAINED_FRAGMENT_PACKETS_PER_SEGMENT` | 8192 |
| `MAX_RETAINED_FRAGMENT_PACKET_BYTES_PER_SEGMENT` | 2097152 |
| `MAX_PENDING_FRAGMENT_PACKET_COUNT` | 65536 |
| `MAX_PENDING_FRAGMENT_PACKET_BYTES` | 16777216 |

Rejection reasons: `malformed_fragment`, `multiple_fragment_sequences`,
`fragment_count`, `fragment_number`, `total_length`, `empty_fragment`,
`fragment_bounds`, `metadata_mismatch`, `conflicting_retransmission`, `overlap`,
`capacity`, `allocation_failed`, `retained_packet_capacity`, `fragment_gap`.

A rejection emits `eventType="encrypted_translate"`, `status="fragment_rejected"`
and the reason. A retired segment emits `eventType="fragment_transport"`,
`status="stream_lost"`, `retiredSegmentCount`, `retiredPacketCount` and
`retiredPacketBytes`, and sets `transport_stream_lost=True`.

`finalize()` returns `True` only when no incomplete segment exists. It retires
the rest with `finalize_incomplete` and caches the result. Calls after
finalization return the original payloads unchanged.

## Key sync and XOR positions

`keysync.py`:

| Name | Value |
| --- | --- |
| `CURRENT_KEY_SYNC_EVENT_CODE` | 602 |
| `KEY_SYNC_EVENT_CODES` | `frozenset({600, 602})` |
| `is_key_sync_event_code(value)` | `bool`, with `int()` coercion |

`ass_radar.relay.event_bridge` uses the key sync event to decode positions:

1. Event 600 or 602 with an exactly 8-byte parameter `0` becomes the XOR code.
   Any other shape clears the code with status `key_sync_invalid`.
2. Event 29 (new character) reads parameter `16` as exactly 8 bytes, XORs it
   with the code, and unpacks two little-endian floats.
3. Event 3 (move) reads parameter `1` bytes 9:17, XORs the same way, and writes
   the result to parameters `4` and `5`.
4. A decoded position must pass `is_plausible_player_position`.

Status names: `key_sync_updated`, `move_decoded`, `move_missing_key`,
`move_payload_too_short`, `move_implausible_position`,
`spawn_position_decoded`, `spawn_position_invalid`,
`spawn_position_missing_key`, `spawn_position_implausible`.

## Safety summary

| Risk | Control |
| --- | --- |
| Huge messages | 1 MiB message cap, 64 KiB mobile payload cap |
| Deep nesting | Depth 64 |
| Fragment flood | 64 segments, 16 MiB total, 4096 fragments per message |
| Bad keys | 32-byte check, ciphertext block alignment check |
| Key leakage | Only lengths and SHA-256 hashes leave the crypto layer |
| Desync | `RelayPhotonTransportDesync` stops the flow in strict mode |
| Replay or damage | Strict API raises coded errors |

## Related reading

- [relay.md](relay.md): how these parts are composed per client.
- [events.md](events.md): route codes and diagnostic-only routes.
- [mobile-core.md](mobile-core.md): what happens to the decoded events.
