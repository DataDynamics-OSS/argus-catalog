/*
 * Copyright 2026 Data Dynamics Inc.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
package io.datadynamics.argus.catalog.collector.impala;

import org.objectweb.asm.*;
import org.objectweb.asm.commons.AdviceAdapter;
import org.objectweb.asm.commons.Method;

import java.lang.instrument.ClassFileTransformer;
import java.security.ProtectionDomain;

/**
 * Impala Frontend 를 위한 ASM 기반 ClassFileTransformer.
 *
 * <p>{@code org.apache.impala.service.Frontend#createExecRequest} 를 계측하여 쿼리 원문·계획·
 * 사용자·위임 사용자 등 쿼리 실행 이벤트를 캡처한다.</p>
 *
 * <h3>Impala 버전 호환성</h3>
 * <table>
 *   <tr><th>버전</th><th>시그니처</th></tr>
 *   <tr><td>3.x (CDP 7.x)</td><td>{@code createExecRequest(TQueryCtx, StringBuilder)}</td></tr>
 *   <tr><td>4.0+ (ASF)</td><td>{@code createExecRequest(PlanCtx)}</td></tr>
 * </table>
 *
 * <p>4.x 에서는 {@code TQueryCtx} 가 {@code PlanCtx} 안에 감싸여 {@code planCtx.getQueryContext()}
 * 로 접근된다. 트랜스포머는 첫 번째 인자를 {@link QueryInterceptor} 에 그대로 넘기고, 인터셉터가
 * 런타임에 리플렉션으로 언랩하여 두 시그니처를 모두 처리한다.</p>
 *
 * <p><b>public</b> 오버로드만 계측한다. private 오버로드
 * {@code createExecRequest(Planner, PlanCtx)} 는 중복 집계를 피하기 위해 건너뛴다.</p>
 */
public class ImpalaQueryTransformer implements ClassFileTransformer {

    private static final String LOG_PREFIX = "[ImpalaQueryAgent] ";

    private static final String TARGET_CLASS = "org/apache/impala/service/Frontend";
    private static final String TARGET_METHOD = "createExecRequest";

    @Override
    public byte[] transform(ClassLoader loader, String className, Class<?> classBeingRedefined,
                            ProtectionDomain protectionDomain, byte[] classfileBuffer) {
        if (!TARGET_CLASS.equals(className)) {
            return null;
        }

        System.out.println(LOG_PREFIX + "Transforming class: " + className);

        try {
            ClassReader cr = new ClassReader(classfileBuffer);
            ClassWriter cw = new ClassWriter(cr, ClassWriter.COMPUTE_FRAMES | ClassWriter.COMPUTE_MAXS);
            ClassVisitor cv = new FrontendClassVisitor(cw);
            cr.accept(cv, ClassReader.EXPAND_FRAMES);
            return cw.toByteArray();
        } catch (Exception e) {
            System.err.println(LOG_PREFIX + "Transform error " + className + ": " + e.getMessage());
            e.printStackTrace();
            return null;
        }
    }

    /**
     * public createExecRequest 오버로드만 계측하는 ClassVisitor.
     */
    private static class FrontendClassVisitor extends ClassVisitor {
        FrontendClassVisitor(ClassVisitor cv) {
            super(Opcodes.ASM9, cv);
        }

        @Override
        public MethodVisitor visitMethod(int access, String name, String descriptor,
                                         String signature, String[] exceptions) {
            MethodVisitor mv = super.visitMethod(access, name, descriptor, signature, exceptions);

            if (!TARGET_METHOD.equals(name)) {
                return mv;
            }

            // public 오버로드만 계측(private createExecRequest(Planner, PlanCtx) 는 건너뜀)
            if ((access & Opcodes.ACC_PUBLIC) == 0) {
                System.out.println(LOG_PREFIX + "Skipping non-public overload: " + name + descriptor);
                return mv;
            }

            System.out.println(LOG_PREFIX + "Instrumenting method: " + name + descriptor);
            return new CreateExecRequestAdvice(mv, access, name, descriptor);
        }
    }

    /**
     * {@code createExecRequest} 전후에 인터셉터 호출을 주입하는 AdviceAdapter.
     *
     * <p>첫 번째 인자를 {@link QueryInterceptor} 에 그대로 넘긴다. 인터셉터가 리플렉션으로
     * 그것이 {@code TQueryCtx}(3.x)인지 {@code PlanCtx}(4.x)인지 판별해 데이터를 추출한다.</p>
     */
    private static class CreateExecRequestAdvice extends AdviceAdapter {

        private static final String INTERCEPTOR =
                "io/datadynamics/argus/catalog/collector/impala/QueryInterceptor";

        private int firstArgLocal = -1;

        CreateExecRequestAdvice(MethodVisitor mv, int access, String name, String desc) {
            super(Opcodes.ASM9, mv, access, name, desc);
        }

        @Override
        protected void onMethodEnter() {
            // 첫 번째 인자 저장(3.x 는 TQueryCtx, 4.x 는 PlanCtx)
            firstArgLocal = newLocal(Type.getType(Object.class));
            loadArg(0);
            storeLocal(firstArgLocal);

            // QueryInterceptor.onQueryStart(arg0) 호출
            loadLocal(firstArgLocal);
            invokeStatic(
                    Type.getType("L" + INTERCEPTOR + ";"),
                    new Method("onQueryStart", "(Ljava/lang/Object;)V")
            );
        }

        @Override
        protected void onMethodExit(int opcode) {
            if (opcode == ARETURN) {
                // 반환값(TExecRequest)이 스택 최상단에 있음
                dup();
                loadLocal(firstArgLocal);
                invokeStatic(
                        Type.getType("L" + INTERCEPTOR + ";"),
                        new Method("onQueryComplete", "(Ljava/lang/Object;Ljava/lang/Object;)V")
                );
            }
        }
    }
}
