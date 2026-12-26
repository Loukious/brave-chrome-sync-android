package org.chromium.components.signin;

import android.security.keystore.KeyGenParameterSpec;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.Key;
import java.security.KeyStoreSpi;
import java.security.Provider;
import java.security.SecureRandom;
import java.security.cert.Certificate;
import java.security.spec.AlgorithmParameterSpec;
import java.util.Collections;
import java.util.Date;
import java.util.Enumeration;
import java.util.HashMap;
import java.util.Map;
import javax.crypto.KeyGeneratorSpi;
import javax.crypto.SecretKey;
import javax.crypto.spec.SecretKeySpec;

/** Stands in for the phone's Keystore service. The cipher itself is the JDK's real AES-GCM. */
public final class FakeKeystore extends Provider {
    static final Map<String, SecretKey> keys = new HashMap<>();

    public FakeKeystore() {
        super("AndroidKeyStore", "1", "test");
        put("KeyStore.AndroidKeyStore", Store.class.getName());
        put("KeyGenerator.AES", Generator.class.getName());
    }

    public static final class Generator extends KeyGeneratorSpi {
        private KeyGenParameterSpec spec;
        protected void engineInit(SecureRandom random) {}
        protected void engineInit(int size, SecureRandom random) {}
        protected void engineInit(AlgorithmParameterSpec params, SecureRandom random) {
            spec = (KeyGenParameterSpec) params;
        }
        protected SecretKey engineGenerateKey() {
            byte[] data = new byte[spec.bits / 8];
            new SecureRandom().nextBytes(data);
            SecretKey key = new SecretKeySpec(data, "AES");
            keys.put(spec.alias, key);
            return key;
        }
    }

    public static final class Store extends KeyStoreSpi {
        public Key engineGetKey(String alias, char[] password) { return keys.get(alias); }
        public void engineLoad(InputStream in, char[] password) {}
        public Certificate[] engineGetCertificateChain(String alias) { return null; }
        public Certificate engineGetCertificate(String alias) { return null; }
        public Date engineGetCreationDate(String alias) { return null; }
        public void engineSetKeyEntry(String a, Key k, char[] p, Certificate[] c) {}
        public void engineSetKeyEntry(String a, byte[] k, Certificate[] c) {}
        public void engineSetCertificateEntry(String a, Certificate c) {}
        public void engineDeleteEntry(String alias) { keys.remove(alias); }
        public Enumeration<String> engineAliases() { return Collections.enumeration(keys.keySet()); }
        public boolean engineContainsAlias(String alias) { return keys.containsKey(alias); }
        public int engineSize() { return keys.size(); }
        public boolean engineIsKeyEntry(String alias) { return keys.containsKey(alias); }
        public boolean engineIsCertificateEntry(String alias) { return false; }
        public String engineGetCertificateAlias(Certificate c) { return null; }
        public void engineStore(OutputStream out, char[] password) {}
    }
}
