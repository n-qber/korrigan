{ lib
, stdenvNoCC
, python3
, gtk3
, gobject-introspection
, wrapGAppsHook3
}:

let
  # numpy + h5py run the YAMNet music/speech classifier
  python = python3.withPackages (ps: [ ps.pygobject3 ps.pycairo ps.numpy ps.h5py ]);
in
stdenvNoCC.mkDerivation {
  pname = "korrigan";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [ ./korrigan.py ./yamnet_np.py ./characters ./data ];
  };

  nativeBuildInputs = [ wrapGAppsHook3 gobject-introspection ];
  buildInputs = [ gtk3 ];
  dontWrapGApps = true; # we wrap python ourselves, below

  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/korrigan $out/bin
    cp -r korrigan.py yamnet_np.py characters data $out/share/korrigan/
    install -Dm644 data/io.github.n_qber.korrigan.desktop -t $out/share/applications
    install -Dm644 data/korrigan.svg \
      $out/share/icons/hicolor/scalable/apps/io.github.n_qber.korrigan.svg
    runHook postInstall
  '';

  # pw-record is deliberately not bundled: it comes from the system's PipeWire, so its
  # version always matches the running sound server.
  postFixup = ''
    makeWrapper ${python}/bin/python3 $out/bin/korrigan \
      "''${gappsWrapperArgs[@]}" \
      --add-flags $out/share/korrigan/korrigan.py \
      --set KORRIGAN_EXEC $out/bin/korrigan
  '';

  meta = {
    description = "A tiny pixel Claude that dances on your Linux desktop when music plays";
    homepage = "https://github.com/n-qber/korrigan";
    license = lib.licenses.asl20;
    platforms = lib.platforms.linux;
    mainProgram = "korrigan";
  };
}
