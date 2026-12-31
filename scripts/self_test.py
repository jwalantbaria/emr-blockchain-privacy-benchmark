"""Run before benchmarking: python scripts/self_test.py
Tests synthetic datasets, category-specific AES-GCM, integrity checks and Laplace output.
Never treat passing tests as a security audit.
"""
import sys
import base64
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datasets import ALGORITHMS, FIELDS, get_category_rows, deidentify_record, aggregate_query
from crypto_utils import create_key, encrypt_record, decrypt_record, to_json_bytes, from_json_bytes, noisy_count


def main():
    assert {k:len(v) for k,v in FIELDS.items()} == {"personal":16,"treatment":7,"history":3}
    for category in ["personal","treatment","history"]:
        rows=get_category_rows(category,10,20261121)
        assert len(rows)==10
        assert len(set(tuple(sorted(x.items())) for x in rows))==10
        deid=deidentify_record(category,rows[0])
        assert deid and set(deid).isdisjoint({"uniquepid","patientunitstayid","treatmentId","pasthistoryid"})
        name,count,sens=aggregate_query(category,rows)
        assert 0<=count<=10 and sens==1 and name
        payload=to_json_bytes(rows[0]); keys=create_key(category)
        expected_bytes={"personal":32,"treatment":24,"history":16}[category]
        assert set(keys)=={"cipher"} and len(keys["cipher"])==expected_bytes
        encrypted=encrypt_record(category,payload,keys)
        envelope=from_json_bytes(encrypted)
        assert envelope["algorithm"]==ALGORITHMS[category]==f"AES-{expected_bytes*8}-GCM"
        assert len(base64.b64decode(envelope["nonce"]))==12
        assert len(base64.b64decode(envelope["tag"]))==16
        assert envelope["nonce"]!=from_json_bytes(encrypt_record(category,payload,keys))["nonce"]
        for field in ("ciphertext","tag","nonce"):
            tampered=dict(envelope)
            v=bytearray(base64.b64decode(tampered[field])); v[0]^=1
            tampered[field]=base64.b64encode(v).decode()
            try: decrypt_record(category,to_json_bytes(tampered),keys)
            except ValueError: pass
            else: raise AssertionError(f"Tampered {field} decrypted")
        for invalid_key in ({"cipher":b"x"*8},{"cipher":b"x"*expected_bytes,"mac":b"x"*32}):
            for fn,arg in ((encrypt_record,payload),(decrypt_record,encrypted)):
                try: fn(category,arg,invalid_key)
                except ValueError: pass
                else: raise AssertionError("Invalid key accepted")
        tampered=dict(envelope,algorithm="DES-CBC-HMAC-SHA256-LEGACY")
        try: decrypt_record(category,to_json_bytes(tampered),keys)
        except ValueError: pass
        else: raise AssertionError("Legacy algorithm accepted")
        decrypted=decrypt_record(category,encrypted,keys)
        assert decrypted==payload
        assert from_json_bytes(decrypted)==rows[0]
        assert encrypted != payload
        try:
            decrypt_record(category,encrypted,create_key(category))
            raise AssertionError("Incorrect key unexpectedly decrypted")
        except ValueError:
            pass
        noisy, noise=noisy_count(count,1.0,1)
        assert abs(noisy-count-noise)<1e-10
        print(category, ALGORITHMS[category], "passed: key length, nonce/tag lengths, round-trip, tamper/wrong-key/legacy rejection, DP count")
    print("Self-tests passed (not a contract compilation or security audit).")


if __name__=="__main__":
    main()
