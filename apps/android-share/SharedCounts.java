package org.operations.inbox;

import android.os.SystemClock;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** A bounded text export. A share proves neither the sending app nor a logged-in identity. */
final class SharedCounts {
    private static final Pattern LINK = Pattern.compile(
        "https://www\\.xiaohongshu\\.com/(?:explore|discovery/item|search_result)/([a-fA-F0-9]{24})/?(?:\\?[^\\s#]{1,1024})?");
    private static final Pattern NUMBER = Pattern.compile(
        "(点赞|评论|收藏)[ \\t]*(?:[：:][ \\t]*|[ \\t]+)(0|[1-9]\\d{0,14}|[1-9]\\d{0,2}(?:,\\d{3}){1,4})(?=\\s|$)");
    private static final Pattern WHEN = Pattern.compile(
        "采样时间[：: ]+([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2}))");
    private final long start = SystemClock.elapsedRealtime();
    private final long wall = System.currentTimeMillis();
    private String note, observed, label;
    private final String[] counts = new String[3];

    static SharedCounts parse(String raw) {
        if (raw == null || raw.length() > 4096) return null;
        SharedCounts data = new SharedCounts();
        for (String line : raw.trim().split("\\r?\\n")) {
            if (!line.trim().isEmpty() && !data.accept(line.trim())) return null;
        }
        return data.note != null && !data.summary().isEmpty() ? data : null;
    }

    private boolean accept(String line) {
        Matcher link = LINK.matcher(line);
        if (link.matches()) {
            if (note != null) return false;
            note = link.group(1).toLowerCase(Locale.ROOT);
            return true;
        }
        Matcher when = WHEN.matcher(line);
        if (when.matches()) {
            if (observed != null) return false;
            try {
                label = when.group(1);
                long instant = OffsetDateTime.parse(label).toInstant().toEpochMilli();
                if (instant < 946684800000L || instant > wall) return false;
                observed = Long.toString(instant);
                return true;
            } catch (DateTimeParseException invalid) { return false; }
        }
        Matcher number = NUMBER.matcher(line);
        int index = 0;
        while (index < line.length()) {
            if (!number.region(index, line.length()).lookingAt()) return false;
            int key = number.group(1).equals("点赞") ? 0 : number.group(1).equals("收藏") ? 1 : 2;
            if (counts[key] != null) return false;
            counts[key] = number.group(2).replace(",", "");
            index = number.end();
            while (index < line.length() && Character.isWhitespace(line.charAt(index))) index++;
        }
        return true;
    }

    private String summary() {
        String[] names = {"点赞", "收藏", "评论"};
        StringBuilder result = new StringBuilder();
        for (int i = 0; i < counts.length; i++) {
            if (counts[i] != null) result.append(names[i]).append(" ").append(counts[i]).append("  ");
        }
        return result.toString().trim();
    }

    String preview() {
        return "笔记 " + note + "\n" + summary() + "\n采样时间 " + (label == null ? "未注明" : label);
    }

    String encode(String event) {
        return String.join(".", "m1", event, note, Long.toString(wall), value(observed),
            value(counts[0]), value(counts[1]), value(counts[2]));
    }

    String snapshot(String record) {
        long age = SystemClock.elapsedRealtime() - start;
        return age >= 0 && age <= 300000 ? record + "." + age : "closed";
    }

    private static String value(String input) { return input == null ? "x" : input; }
}
