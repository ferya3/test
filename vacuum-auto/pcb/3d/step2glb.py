import sys
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString, TCollection_AsciiString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.RWGltf import RWGltf_CafWriter
from OCP.OCP.collections import IndexedDataMap_TCollection_AsciiString_TCollection_AsciiString as InfoMap
from OCP.Message import Message_ProgressRange
from OCP.IFSelect import IFSelect_RetDone

doc = TDocStd_Document(TCollection_ExtendedString("doc"))
r = STEPCAFControl_Reader(); r.SetColorMode(True); r.SetNameMode(True)
assert r.ReadFile(sys.argv[1]) == IFSelect_RetDone
r.Transfer(doc)
shape = r.Reader().OneShape()          # shares TShapes with the XCAF document
BRepMesh_IncrementalMesh(shape, 0.05, False, 0.3, True)
w = RWGltf_CafWriter(TCollection_AsciiString(sys.argv[2]), True)
w.Perform(doc, InfoMap(), Message_ProgressRange())
print("ok")
