# สภาพแวดล้อมพัฒนา Linux แบบปิด

ใช้ Docker Engine ที่เปิด BuildKit, Compose v2 และ Python 3.10+ บนเครื่องทดสอบส่วนตัว เริ่มจากราก repository อ่าน NOTICE.md ก่อนใช้งาน สิทธิ์ GPL-3.0 ครอบคลุมส่วนที่เขียนใหม่ตามประกาศของโครงการ ส่วน GameCode โปรโตคอลและตารางเกมมีข้อสงวนสิทธิ์ต่างหาก การ build ในเครื่องไม่ได้ให้สิทธิ์เผยแพร่ image หรือข้อมูลเหล่านี้ อย่า push image หรือส่ง build context ไปยัง builder ที่ไม่ได้รับอนุญาต

## สร้างและตรวจ

```sh
docker compose -f compose.dev.yaml config -q
docker compose -f compose.dev.yaml build
python3 dev/regression.py
```

มาตรฐานใช้ global.json ล็อก .NET SDK 10.0.405 และ NuGet แบบ locked mode หากเครื่องใช้ vfs และพื้นที่ไม่พอสำหรับ SDK หลายชั้น ให้ติดตั้ง SDK รุ่นที่กำหนดแล้วใช้ `sh dev/build-local.sh` แทนขั้น build เพื่อ publish บนเครื่องก่อนสร้างชั้น runtime จาก Dockerfile เดิม บน Docker รุ่นที่ยังรองรับ legacy builder ใช้ `DOCKER_BUILDKIT=0 sh dev/build-local.sh` ได้หาก BuildKit ใช้งานไม่ได้ วิธีนี้ใช้กับสถาปัตยกรรมเครื่องปัจจุบันเท่านั้น

dev/regression.py ใช้ image durango-local:dev สร้างโปรเจกต์ Compose ชื่อสุ่ม ยืนยัน non-root และ network none สมัครบัญชีชั่วคราวผ่าน gateway แล้วสร้างตัวละคร หยุดด้วย SIGTERM สร้าง container ใหม่ และเปรียบเทียบบัญชี การผูก IP เลขตัวละคร ชื่อและระดับก่อนและหลัง จากนั้นรันทดสอบออนไลน์และลบเฉพาะ volume ของรอบทดสอบ ใช้แทนชุดเก่า --restart-persistence-check ซึ่งออกแบบให้ลดการตรวจบัญชีและเปิดคำสั่งพิเศษ ห้ามใช้ชุดเก่าในสภาพแวดล้อมนี้

## รันเพื่อพัฒนา

```sh
docker compose -f compose.dev.yaml up -d --no-build --wait
docker compose -f compose.dev.yaml exec -T server dotnet test-client/DurangoTestClient.dll --ready-check
docker compose -f compose.dev.yaml exec -T server dotnet test-client/DurangoTestClient.dll --smoke-check
docker compose -f compose.dev.yaml down
```

ไม่มีการเปิดพอร์ตสู่ host ใช้ exec ภายใน container เท่านั้น health ตรวจ HTTP /knock ส่วน ready ตรวจ HTTP, UDP 8191 และ TCP 8191/8192 เพิ่มเติม ทั้งสองไม่รับรองความครบถ้วนของ terrain หรือ gameplay ใช้ down โดยไม่ใส่ -v เพื่อเก็บ saves และ config ไว้ volume ใหม่จะได้ config เริ่มต้นจาก image จากนั้นแก้ไข config/config.json ใน volume ของตัวเอง การ build ซ้ำไม่เขียนทับ config เดิม อย่าใช้หลาย instance เขียน volume เดียวกัน

หากต้องทดสอบแบบออฟไลน์ ให้ใช้ไดเรกทอรีว่างสำหรับผล publish

```sh
out=$(mktemp -d)
sh dev/publish.sh "$out"
for suite in save world-persistence blueprint-requirements; do
    dotnet "$out/test-client/DurangoTestClient.dll" "--$suite-check"
done
```

การทดสอบ ChunkStreamCheck จำลองระยะมองเห็น 1 ขณะที่ config มาตรฐานส่งระยะ 2 ใช้เฉพาะ volume ทดลองแยกสำหรับเปรียบเทียบค่า World.ChunkSendRange หลังสมัครและผูกบัญชี ไม่มีการแก้ค่าเริ่มต้นใน repository

## ARM64

```sh
docker buildx build --platform linux/arm64 --load -t durango-local:arm64 .
docker image inspect --format '{{.Os}}/{{.Architecture}}' durango-local:arm64
```

stage แรกใช้สถาปัตยกรรมของ builder เพื่อ publish managed DLL แบบไม่มี apphost ส่วน stage สุดท้ายเลือก runtime ตาม target และไม่เรียก RUN ผล inspect บอกชนิด image เท่านั้น ต้องทดสอบซ้ำบนเครื่อง ARM64 จริงก่อนรับรองการทำงาน
