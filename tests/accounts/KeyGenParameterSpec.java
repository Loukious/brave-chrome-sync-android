package android.security.keystore;

import java.security.spec.AlgorithmParameterSpec;
import java.util.List;

public final class KeyGenParameterSpec implements AlgorithmParameterSpec {
    public String alias;
    public int bits;

    public static final class Builder {
        private final KeyGenParameterSpec spec = new KeyGenParameterSpec();
        public Builder(String alias, int purposes) {
            assert purposes == 3; // Encrypt and decrypt only.
            spec.alias = alias;
        }
        public Builder setBlockModes(String... modes) {
            assert List.of(modes).equals(List.of("GCM"));
            return this;
        }
        public Builder setEncryptionPaddings(String... paddings) {
            assert List.of(paddings).equals(List.of("NoPadding"));
            return this;
        }
        public Builder setKeySize(int size) {
            spec.bits = size;
            return this;
        }
        public KeyGenParameterSpec build() { return spec; }
    }
}
