package org.operations.lessonlab;

import java.util.UUID;

/** No persistence, network, free-form strings, submit action or account credentials. */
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

    void reset() {
        phase = "idle";
        result = draft = nonce = "none";
        allowed = "";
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
        return String.join(".", "v1", account, phase, "q" + choice, result, draft, nonce);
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
