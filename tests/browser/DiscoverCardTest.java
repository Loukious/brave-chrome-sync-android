package org.chromium.chrome.browser.discover;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

/** Reads made-up feed cards. The real format is undocumented, so field numbers must not matter. */
public class DiscoverCardTest {
    private static final String TITLE = "A headline that is long enough to be one";
    private static final String URL = "https://news.example/story?id=1";
    private static final String IMAGE = "https://encrypted-tbn0.gstatic.com/images?q=1";

    private static byte[] field(int number, byte[] value) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        varint(out, (long) number << 3 | 2);
        varint(out, value.length);
        out.writeBytes(value);
        return out.toByteArray();
    }

    private static void varint(ByteArrayOutputStream out, long value) {
        for (; value > 127; value >>>= 7) out.write((int) value & 127 | 128);
        out.write((int) value);
    }

    /** Nests every text one level deeper than the one before, next to a number. */
    private static byte[] card(String... texts) {
        byte[] message = new byte[0];
        for (int i = texts.length - 1; i >= 0; i--) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            varint(out, 7 << 3);
            varint(out, 300);
            out.writeBytes(field(i + 1, texts[i].getBytes(StandardCharsets.UTF_8)));
            if (message.length > 0) out.writeBytes(field(i + 20, message));
            message = out.toByteArray();
        }
        return message;
    }

    public static void main(String[] args) {
        DiscoverCard card = DiscoverCard.parse(card("The Example", TITLE, IMAGE, URL));
        assert card.title.equals(TITLE) && card.url.equals(URL);
        assert card.imageUrl.equals(IMAGE) && card.publisher.equals("The Example");

        // The headline, not the longer labels for screen readers that follow it.
        card = DiscoverCard.parse(card("The Example", TITLE, URL, "Card Menu " + TITLE));
        assert card.title.equals(TITLE);

        // Ordinary stories are read by field number, so even odd contents are right.
        ByteArrayOutputStream content = new ByteArrayOutputStream();
        content.writeBytes(field(2, field(1, IMAGE.getBytes(StandardCharsets.UTF_8))));
        content.writeBytes(field(3, "Short".getBytes(StandardCharsets.UTF_8)));
        content.writeBytes(field(5, "lower case".getBytes(StandardCharsets.UTF_8)));
        content.writeBytes(field(6, field(1, "5h".getBytes(StandardCharsets.UTF_8))));
        content.writeBytes(field(10, card(URL, "Open in new tab in group")));
        card = DiscoverCard.parse(field(9, field(523446519, field(7, content.toByteArray()))));
        assert card.title.equals("Short") && card.publisher.equals("lower case");
        assert card.age.equals("5h") && card.imageUrl.equals(IMAGE) && card.url.equals(URL);
        assert card.iconUrl == null;

        // Not stories, or not messages at all.
        assert DiscoverCard.parse(card(TITLE)) == null;
        assert DiscoverCard.parse(card(URL)) == null;
        assert DiscoverCard.parse(new byte[0]) == null;
        assert DiscoverCard.parse(new byte[] {-1, -1, -1, 0, 5}) == null;

        // Ads, with and without a label in a known language.
        for (String ad :
                new String[] {
                    "Sponsored",
                    "ad_hero_mobile_chrome_m4.eml|0123456789abcdef",
                    "\n-ad_hero_mobile_chrome_m4.eml|0123456789abcdef",
                    "https://www.googleadservices.com/pagead/aclk?sa=L&adurl=https://shop.example",
                    "https://ad.doubleclick.net/ddm/trackclk/N1",
                    "https://www.google.com/aclk?sa=l",
                    "https://tpc.googlesyndication.com/simgad/1"
                }) {
            assert DiscoverCard.parse(card("Shop", TITLE, IMAGE, URL, ad)) == null : ad;
        }
        // Stories about advertising are not ads.
        assert DiscoverCard.parse(card("Sponsored posts explained to everyone", URL)) != null;
        assert DiscoverCard.parse(card(TITLE, "https://example.com/doubleclick.net")) != null;
        assert DiscoverCard.parse(card(TITLE, URL, "article_ad_free.eml|01")) != null;
        System.out.println("Discover cards OK");
    }
}
