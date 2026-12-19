package org.operations.lessonlab;

import android.content.SharedPreferences;
import java.util.UUID;

/** Only an explicit offline board save persists a bounded receipt. */
final class Lesson {
    static final String[] TOPICS = {"山野", "海岸", "书店"};
    static final String[] TITLES = {"山野漫步", "海岸观潮", "书店一日"};
    static final String[] SUMMARIES = {"沿小径寻找春色", "从栈桥眺望浪花", "在窗边读一本书"};

    String account = "alpha";
    int choice = 0;
    String result = "none";
    String draft = "none";
    String phase = "idle";
    String nonce = "none";
    private long deadline;
    private String allowed = "";
    private String permit = "";

    void reset() {
        phase = "idle";
        result = draft = nonce = "none";
        allowed = "";
        permit = "";
        deadline = 0;
    }

    void select(int index) {
        reset();
        choice = index;
    }

    void search() {
        reset();
        result = "item" + choice;
    }

    void fill(boolean summary) {
        if (!phase.equals("idle") || result.equals("none")) return;
        draft = (summary ? "summary" : "title") + choice;
    }

    String text() {
        if (draft.equals("none")) return "";
        return draft.startsWith("summary") ? SUMMARIES[choice] : TITLES[choice];
    }

    void share(long now) {
        if (!phase.equals("idle") || result.equals("none")) return;
        expose("sample", now);
    }

    void arm(String mode, long now) {
        reset();
        if (!mode.matches("search|summary|title")) return;
        allowed = mode;
        expose("armed", now);
    }

    private void expose(String next, long now) {
        phase = next;
        nonce = UUID.randomUUID().toString();
        deadline = now + 90000;
    }

    String snapshot(long now) {
        if (now >= deadline || phase.equals("idle")) return "closed";
        String sample = String.join(".", "v1", account, phase, "q" + choice, result, draft, nonce);
        return phase.equals("saved") ? sample + "." + permit : sample;
    }

    void prepare(SharedPreferences board, long now) {
        String saved = board.getString(account + choice, null);
        if (saved != null) {
            String[] receipt = saved.split("[.]");
            search();
            fill(receipt[0].equals("summary" + choice));
            expose("saved", now);
            nonce = receipt[1];
            permit = receipt[2];
        } else if (!draft.equals("none") && (phase.equals("receipt") || phase.equals("idle"))) {
            expose("ready", now);
        }
    }

    boolean save(SharedPreferences board, String arg, long now) {
        String key = account + choice;
        if (!phase.equals("ready") || now >= deadline || board.contains(key)
                || !arg.startsWith(nonce + ".") || !arg.substring(37).matches("[a-f0-9]{32}")) return false;
        if (!board.edit().putString(key, draft + "." + arg).commit()) {
            reset();
            return false;
        }
        prepare(board, now);
        return true;
    }

    boolean run(String arg, long now) {
        if (!phase.equals("armed") || now >= deadline || !(nonce + "." + allowed).equals(arg)) return false;
        String mode = allowed;
        String attempt = nonce;
        search();
        if (!mode.equals("search")) fill(mode.equals("summary"));
        phase = "receipt";
        nonce = attempt;
        deadline = now + 90000;
        return true;
    }
}
