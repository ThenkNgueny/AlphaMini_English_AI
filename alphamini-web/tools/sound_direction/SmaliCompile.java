import brut.androlib.smali.SmaliBuilder;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.writer.builder.DexBuilder;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;

public final class SmaliCompile {
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("usage: SmaliCompile <smali-dir> <out.dex>");
        Path root = Path.of(args[0]);
        File out = new File(args[1]);
        DexBuilder dex = new DexBuilder(new Opcodes(25));
        SmaliBuilder smali = new SmaliBuilder(25);
        try (var stream = Files.walk(root)) {
            for (Path p : stream.filter(x -> x.toString().endsWith(".smali")).sorted(Comparator.comparing(Path::toString)).toList()) {
                if (!smali.buildFile(p.toFile(), dex)) throw new IllegalStateException("smali build failed: " + p);
            }
        }
        dex.writeTo(new FileDataStore(out));
        System.out.println(out.getAbsolutePath() + " " + out.length());
    }
}
