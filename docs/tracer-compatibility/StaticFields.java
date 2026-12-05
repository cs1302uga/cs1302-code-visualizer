public class StaticFields extends ZBase {
    static int zebra = 31;
    static int alpha = 32;
    static int hidden = 33;
    public static void main(String[] args) {
        System.out.println(zebra + alpha + hidden + inherited + ZBase.hidden);
    }
}
class ZBase extends java.util.ArrayList<Object> {
    static Object shared = new Object();
    static int inherited = 41;
    static int hidden = 42;
}
